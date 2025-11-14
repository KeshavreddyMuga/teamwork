import os
from flask import Flask, request, redirect, session, url_for, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_socketio import SocketIO, emit, join_room
from werkzeug.utils import secure_filename
from flask_mail import Mail, Message

# ----------------------------
# Config
# ----------------------------
app = Flask(__name__)
app.secret_key = "team_secret_key"
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///team_workspace.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'uploads'

# Email configuration (replace with your email & app password)
app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = 'keshavareddymuga@gmail.com '      # <-- Replace with your Gmail
app.config['MAIL_PASSWORD'] = 'qsggsnebvaafshqb'         # <-- Replace with Gmail App Password
app.config['MAIL_DEFAULT_SENDER'] = 'keshavareddymuga@gmail.com '

mail = Mail(app)
db = SQLAlchemy(app)
socketio = SocketIO(app, async_mode='threading')
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# ----------------------------
# Models
# ----------------------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    email = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(200))

class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    weeks = db.Column(db.Integer, default=1)
    current_week = db.Column(db.Integer, default=1)

class ProjectWeek(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'))
    week_number = db.Column(db.Integer)
    file_name = db.Column(db.String(200))
    uploaded_by = db.Column(db.String(100))
    description = db.Column(db.Text)
    go_next_members = db.Column(db.Text, default="")  # comma-separated user IDs

# ----------------------------
# Helper: Send Email
# ----------------------------
def send_email_notification(subject, body, recipients):
    try:
        msg = Message(subject=subject, body=body, recipients=recipients)
        mail.send(msg)
    except Exception as e:
        print(f"Email sending failed: {e}")

# ----------------------------
# Home / Register / Login
# ----------------------------
@app.route('/')
def home():
    return "<h2>Team Workspace Organizer</h2><a href='/register'>Register</a> | <a href='/login'>Login</a>"

@app.route('/register', methods=['GET','POST'])
def register():
    if request.method=='POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip().lower()
        password = request.form['password'].strip()
        if User.query.filter_by(email=email).first():
            return "<h3>Email already exists. <a href='/login'>Login here</a></h3>"
        db.session.add(User(name=name,email=email,password=password))
        db.session.commit()
        return "<h3>Registration successful! <a href='/login'>Login here</a></h3>"
    return """
    <h2>Register</h2>
    <form method='POST'>
        Name: <input name='name' required><br>
        Email: <input name='email' required><br>
        Password: <input type='password' name='password' required><br>
        <button type='submit'>Register</button>
    </form>
    <a href='/login'>Already have account? Login</a>
    """

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method=='POST':
        email = request.form['email'].strip().lower()
        password = request.form['password'].strip()
        user = User.query.filter_by(email=email).first()
        if user and user.password == password:
            session['user_id'] = user.id
            session['user_name'] = user.name
            return redirect('/dashboard')
        return "<h3>Invalid Credentials. <a href='/login'>Try Again</a></h3>"
    return """
    <h2>Login</h2>
    <form method='POST'>
        Email: <input name='email' required><br>
        Password: <input type='password' name='password' required><br>
        <button type='submit'>Login</button>
    </form>
    <a href='/register'>New user? Register</a>
    """

@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

# ----------------------------
# Dashboard
# ----------------------------
@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect('/login')
    projects = Project.query.all()
    project_list = "".join([f"<li><a href='/project/{p.id}'>{p.name}</a></li>" for p in projects])
    return f"""
    <h2>Welcome {session['user_name']}</h2>
    <h3>Create Project:</h3>
    <form method='POST' action='/create_project'>
        <input name='name' placeholder='Project Name' required>
        <input type='number' name='weeks' placeholder='No of Weeks' min='1' required>
        <button type='submit'>Create Project</button>
    </form>
    <h3>Existing Projects:</h3>
    <ul>{project_list if project_list else 'No projects yet.'}</ul>
    <a href='/logout'>Logout</a>
    """

@app.route('/create_project', methods=['POST'])
def create_project():
    name = request.form['name'].strip()
    weeks = int(request.form['weeks'])
    db.session.add(Project(name=name,weeks=weeks))
    db.session.commit()
    return redirect('/dashboard')

# ----------------------------
# Download uploaded file
# ----------------------------
@app.route('/download/<filename>')
def download_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename, as_attachment=True)

# ----------------------------
# Project Page
# ----------------------------
@app.route('/project/<int:project_id>', methods=['GET','POST'])
def project_page(project_id):
    if 'user_id' not in session:
        return redirect('/login')
    project = Project.query.get_or_404(project_id)
    current_week = project.current_week
    week_records = ProjectWeek.query.filter_by(project_id=project.id, week_number=current_week).all()

    # File Upload
    if request.method=='POST' and 'file' in request.files:
        f = request.files['file']
        desc = request.form.get('description','')
        filename = secure_filename(f.filename)
        f.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
        week = ProjectWeek(project_id=project.id, week_number=current_week,
                           file_name=filename, description=desc,
                           uploaded_by=session['user_name'])
        db.session.add(week)
        db.session.commit()

        # Socket Notification
        socketio.emit('notify', {'msg': f"{session['user_name']} uploaded '{filename}'"},
                      room=f'project{project.id}_week{current_week}')

        # Email Notification
        emails = [u.email for u in User.query.all()]
        send_email_notification(
            subject=f"Project Update: {project.name}",
            body=f"{session['user_name']} uploaded '{filename}' for Week {current_week}",
            recipients=emails
        )
        return redirect(url_for('project_page', project_id=project_id))

    # Go Next / Finish
    total_members = User.query.count()
    go_next_members_set = set()
    for w in week_records:
        if w.go_next_members:
            go_next_members_set.update(w.go_next_members.split(','))
    user_id_str = str(session['user_id'])
    if request.args.get('go_next') and user_id_str not in go_next_members_set:
        for w in week_records:
            members = w.go_next_members.split(',') if w.go_next_members else []
            members.append(user_id_str)
            w.go_next_members = ",".join(members)
        db.session.commit()

        # Notifications
        socketio.emit('notify', {'msg': f"{session['user_name']} clicked Go Next"},
                      room=f'project{project.id}_week{current_week}')
        emails = [u.email for u in User.query.all()]
        send_email_notification(
            subject=f"Project Update: {project.name}",
            body=f"{session['user_name']} clicked Go Next for Week {current_week}",
            recipients=emails
        )

        # Check completion
        total_go_next = len(set(m for w in week_records for m in (w.go_next_members.split(',') if w.go_next_members else [])))
        if total_go_next >= total_members:
            if project.current_week < project.weeks:
                project.current_week += 1
                db.session.commit()
                socketio.emit('notify', {'msg': f"All members moved to Week {project.current_week}"},
                              room=f'project{project.id}_week{project.current_week}')
                send_email_notification(
                    subject=f"Project Update: {project.name}",
                    body=f"All members moved to Week {project.current_week}",
                    recipients=emails
                )
            else:
                # Project Completed
                socketio.emit('notify', {'msg': "Project Completed!"},
                              room=f'project{project.id}_week{current_week}')
                send_email_notification(
                    subject=f"Project Completed: {project.name}",
                    body="The project has been completed by all team members!",
                    recipients=emails
                )
                return redirect(url_for('project_completed', project_id=project.id))

        return redirect(url_for('project_page', project_id=project_id))

    # Week history buttons
    week_buttons = "".join([f"<a href='/project/{project.id}/week/{i}'><button>Week {i} Details</button></a> "
                            for i in range(1, project.current_week+1)])
    progress = int((project.current_week/project.weeks)*100)

    # Display uploaded files
    files_html = ""
    for w in week_records:
        download_link = f"<a href='/download/{w.file_name}'>Download</a>" if w.file_name else ""
        files_html += f"<p>{w.uploaded_by} uploaded: {w.file_name} {download_link}<br>Description: {w.description}</p>"

    return f"""
    <h2>Project: {project.name} - Week {current_week}</h2>
    <p>Progress: {progress}%</p>
    <h3>Week History:</h3>
    {week_buttons}<hr>
    {files_html if files_html else '<p>No files uploaded yet.</p>'}
    <form method='POST' enctype='multipart/form-data'>
        Upload File: <input type='file' name='file'><br>
        Description: <input name='description'><br>
        <button type='submit'>Upload</button>
    </form>
    <a href='?go_next=1'>{'Go Next Week' if project.current_week<project.weeks else 'Finish Project'}</a>
    <hr>
    <div id='chat'></div>
    <input id='msg' placeholder='Type message...'>
    <button onclick='sendMsg()'>Send</button>
    <div id='notify'></div>
    <div id='online'></div>
    <br><a href='/dashboard'>Back to Dashboard</a>
    <br><a href='/logout'>Logout</a>
    <script src='https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.6.1/socket.io.min.js'></script>
    <script>
    const socket = io();
    const username = "{session.get('user_name')}";
    const room = 'project{project.id}_week{current_week}';
    socket.emit('join', {{room: room}});
    socket.on('receive_message', function(d){{
        document.getElementById('chat').innerHTML += `<p><b>${{d.user}}:</b> ${{d.message}}</p>`;
    }});
    socket.on('notify', function(d){{
        document.getElementById('notify').innerHTML += `<p style='color:green;'>${{d.msg}}</p>`;
    }});
    function sendMsg(){{
        const msg = document.getElementById('msg').value;
        socket.emit('send_message', {{room: room, user: username, message: msg}});
        document.getElementById('msg').value='';
    }}
    </script>
    """

# ----------------------------
# Project Completed Page
# ----------------------------
@app.route('/project_completed/<int:project_id>')
def project_completed(project_id):
    if 'user_id' not in session:
        return redirect('/login')
    project = Project.query.get_or_404(project_id)
    return f"""
    <h2>Project: {project.name}</h2>
    <h3>Successfully Completed!</h3>
    <p>All team members have finished the project.</p>
    <a href='/dashboard'>Back to Dashboard</a>
    """

# ----------------------------
# Week Details Page
# ----------------------------
@app.route('/project/<int:project_id>/week/<int:week_number>')
def week_details(project_id, week_number):
    if 'user_id' not in session:
        return redirect('/login')
    weeks = ProjectWeek.query.filter(ProjectWeek.project_id==project_id,
                                     ProjectWeek.week_number<=week_number).all()
    details_html = ""
    for w in weeks:
        file_link = f"<a href='/download/{w.file_name}'>Download</a>" if w.file_name else "No file"
        details_html += f"<p>Week {w.week_number}: File: {w.file_name} {file_link} by {w.uploaded_by}<br>Description: {w.description}</p><hr>"
    return f"""
    <h2>Project Week Details (Up to Week {week_number})</h2>
    {details_html if details_html else '<p>No files uploaded yet.</p>'}
    <a href='/project/{project_id}'>Back to Project</a>
    """

# ----------------------------
# Socket.IO
# ----------------------------
online_users = set()
@socketio.on('join')
def on_join(data):
    join_room(data['room'])
    online_users.add(request.sid)
    emit('online_count', {'count': len(online_users)}, room=data['room'])

@socketio.on('disconnect')
def on_disconnect():
    online_users.discard(request.sid)

@socketio.on('send_message')
def handle_message(data):
    emit('receive_message', data, room=data['room'])

# ----------------------------
# Run App
# ----------------------------
if __name__=='__main__':
    with app.app_context():
        db.create_all()
    socketio.run(app, debug=True, use_reloader=False, host='0.0.0.0', port=5000)
