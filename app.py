from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_socketio import SocketIO, emit, join_room
import sqlite3
import os
from werkzeug.security import generate_password_hash, check_password_hash
from group_routes import group_bp

app = Flask(__name__)
app.secret_key = '1234'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

app.register_blueprint(group_bp)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'messenger.db')

# users_online: map lowercase_username -> { 'sid': socketid, 'name': originalName }
users_online = {}       #(users1,{'name':'Arham', 'sid':123})

# --- DB helpers ---
def get_db_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

# --- Routes ---
@app.route('/')
def home():
    return redirect(url_for('login'))

@app.route('/signup', methods=['GET', 'POST'])
def signup():

    special_chars = set("!@#$%^&*()_-+=<>?/|{}[]~")
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        phone = request.form.get('phone', '').strip()
        password = request.form.get('password', '').strip()

        if not (name and phone and password):
            flash("Please fill all fields", "error")
            return render_template('signup.html')
        
        special_chars = "!@#$%^&*()_+=-{}[]|:;<>?,./"

        has_digit = any(c.isdigit() for c in name)
        has_special = any(c in special_chars for c in name)

        if (
            len(name) < 3 or
            not (has_digit or has_special) or
            not all(c.isalnum() or c in special_chars for c in name)
        ):
            flash("Invalid username: must be at least 3 chars, contain a digit or special character, and use valid characters only.", "error")
            return render_template('signup.html')


        if len(phone) != 11 or not(phone.isdigit()):
            flash("⚠️Phone number should be of 11 digits and valid", "error")
            return render_template('signup.html')
        
        
        if len(password) < 8 or not any(char in special_chars for char in password) or not any(c.isdigit() for c in password):
            flash("⚠️Password should be atleast 8 characters long and contain atleast one special character.")
            return render_template('signup.html')
        conn = get_db_connection()
        c = conn.cursor()

        existing_user_name = c.execute("SELECT * FROM users WHERE name = ?", (name,)).fetchone()
        existing_user_phone = c.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()
        
        
        if existing_user_name:
            flash("Username already taken! Choose another one.", "error")
            conn.close()
            return render_template('signup.html')

        if existing_user_phone:
            flash("Phone already registered!", "error")
            conn.close()
            return render_template('signup.html')
        
        hashed = generate_password_hash(password)
        c.execute(
            "INSERT INTO users (name, phone, password) VALUES (?, ?, ?)",
            (name, phone, hashed)
        )
        conn.commit()
        conn.close()

        flash("Signup successful — now login.", "success")
        return redirect(url_for('login'))


    return render_template('signup.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        phone = request.form.get('phone', '').strip()
        password = request.form.get('password', '').strip()

        if not (phone and password):
            flash("⚠️Fill both phone and password", "error")
            return render_template('login.html')
        
        if len(phone) != 11:
            flash("⚠️Phone number should be of 11 digits", "phone_error")
            return render_template('login.html')
        
        
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE phone=?", (phone,))
        user = c.fetchone()
        conn.close()
        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            session['user_name'] = user['name']
            return redirect(url_for('chat'))
        else:
            flash("Invalid phone or password", "error")

    return render_template('login.html')        #this is for get request

@app.route('/chat')
def chat():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    return render_template('chat.html', username=session.get('user_name'))

@app.route('/online_users', methods=['GET'])
def online_users():
    names = [info['name'] for info in users_online.values()]
    return ", ".join(names)

# --- SocketIO events ---
@socketio.on('connect')
def on_connect():
    # no-op: client should send 'join' with username after connection
    pass

@socketio.on('disconnect')
def on_disconnect():
    # remove from users_online if exists
    sid = request.sid
    remove_keys = [k for k,v in users_online.items() if v['sid'] == sid]
    for k in remove_keys:
        name = users_online[k]['name']
        users_online.pop(k, None)
        # broadcast updated online list
        socketio.emit('online_users', [info['name'] for info in users_online.values()], broadcast=True)
        socketio.emit('user_left', {'username': name}, broadcast=True)

@socketio.on('join')
def handle_join(data):          
    try:
        raw = data.get('username', '') or ''
        username = raw.strip()

        if not username:
            emit('error', {'msg': 'Invalid username!'})
            return

        key = username.lower()

        users_online[key] = {'sid': request.sid, 'name': username}

        # users_online = {'Tahir12',{'sid':123, 'name':'Tahir Ali'}}
        
        join_room(key)  # user ka private room (lowercase)

        # ------ BROADCAST FIX -------
        # online users list broadcast to all
        socketio.emit(
            'online_users',
            [info['name'] for info in users_online.values()],
            to=None                 # broadcast to everyone
        )

        # notify all users someone joined
        socketio.emit(
            'user_joined',
            {'username': username},
            to=None                 # broadcast to everyone
        )
        # ---------------------------------

    except Exception as e:
        emit('error', {'msg': f'Join error: {str(e)}'})


@socketio.on('send_message')
def handle_send(data):
    try:
        sender_raw = data.get('sender', '') or ''
        recipient_raw = data.get('recipient', '') or ''
        message = (data.get('message') or '').strip()

        sender = sender_raw.strip()
        recipient = recipient_raw.strip()
        if not sender or not recipient:
            emit('error', {'msg': 'Sender or recipient missing!'}, room=request.sid)
            return
        if not message:
            emit('error', {'msg': 'Cannot send empty message!'}, room=request.sid)
            return

        # normalize keys (lowercase rooms)
        sender_key = sender.lower()
        recipient_key = recipient.lower()

        # check DB entries (case-insensitive)
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT id FROM users WHERE LOWER(name)=LOWER(?)", (sender,))
        srow = c.fetchone()
        if not srow:
            emit('error', {'msg': 'Sender not found in DB!'}, room=request.sid)
            conn.close()
            return
        sender_id = srow['id']

        c.execute("SELECT id FROM users WHERE LOWER(name)=LOWER(?)", (recipient,))
        rrow = c.fetchone()
        if not rrow:
            emit('error', {'msg': f"Recipient '{recipient}' not found!"}, room=request.sid)
            conn.close()
            return
        receiver_id = rrow['id']

        # check recipient online
        if recipient_key not in users_online:
            emit('error', {'msg': f"{recipient} is offline!"}, room=request.sid)
            conn.close()
            return

        # save message
        c.execute("INSERT INTO messages (sender_id, receiver_id, message) VALUES (?, ?, ?)",
                  (sender_id, receiver_id, message))
        conn.commit()
        conn.close()

        # emit to recipient room and sender room
        socketio.emit('receive_message', {'sender': sender, 'message': message}, room=recipient_key)
        socketio.emit('receive_message', {'sender': 'Me', 'message': message}, room=sender_key)

    except Exception as e:
        emit('error', {'msg': f"Server error: {str(e)}"}, room=request.sid)

@socketio.on('send_file')
def handle_file(data):
    try:
        sender_raw = data.get('sender', '') or ''
        recipient_raw = data.get('recipient', '') or ''
        filename = (data.get('filename') or '').strip()
        filedata = data.get('filedata', '')  # base64 string (no data: prefix)

        sender = sender_raw.strip()
        recipient = recipient_raw.strip()
        if not sender or not recipient:
            emit('error', {'msg': 'Sender or recipient missing!'}, room=request.sid)
            return
        if not filename or not filedata:
            emit('error', {'msg': 'Invalid file data!'}, room=request.sid)
            return

        sender_key = sender.lower()
        recipient_key = recipient.lower()

        # check recipient online
        if recipient_key not in users_online:
            emit('error', {'msg': f"{recipient} is offline!"}, room=request.sid)
            return

        # optional file size limit (base64 size). ~5MB limit example
        if len(filedata) > 5 * 1024 * 1024:
            emit('error', {'msg': 'File too large (limit ~5MB).'}, room=request.sid)
            return

        # forward file to recipient and send back to sender (so they can show sent file)
        socketio.emit('receive_file', {
            'sender': sender,
            'filename': filename,
            'filedata': filedata
        }, room=recipient_key)

        socketio.emit('receive_file', {
            'sender': 'Me',
            'filename': filename,
            'filedata': filedata
        }, room=sender_key)

    except Exception as e:
        emit('error', {'msg': f'File transfer error: {str(e)}'}, room=request.sid)

@socketio.on('typing')
def handle_typing(data):
    sender = data.get('sender', '').strip()
    recipient = data.get('recipient', '').strip()
    if sender and recipient:
        socketio.emit('typing', {'sender': sender}, room=recipient.lower())

@socketio.on('stop_typing')
def handle_stop_typing(data):
    sender = data.get('sender', '').strip()
    recipient = data.get('recipient', '').strip()
    if sender and recipient:
        socketio.emit('stop_typing', {'sender': sender}, room=recipient.lower())

if __name__ == '__main__':
    #LAN
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)
