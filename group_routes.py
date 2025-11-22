from flask import Blueprint, render_template, request, session, redirect
import sqlite3, os

group_bp = Blueprint("group_bp", __name__)

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "messenger.db")

def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

@group_bp.route("/groups")
def groups():
    uid = session.get("user_id")
    con = db()
    cur = con.cursor()
    cur.execute("""
        SELECT g.id, g.group_name
        FROM groups g
        JOIN group_members gm ON gm.group_id = g.id
        WHERE gm.user_id=?
    """, (uid,))
    groups = cur.fetchall()
    return render_template("groups.html", groups=groups)

@group_bp.route("/create_group", methods=["POST"])
def create_group():
    name = request.form.get("group_name")
    uid = session.get("user_id")
    con = db()
    cur = con.cursor()
    cur.execute("INSERT INTO groups (group_name, created_by) VALUES (?,?)", (name, uid))
    gid = cur.lastrowid
    cur.execute("INSERT INTO group_members (group_id, user_id) VALUES (?,?)", (gid, uid))
    con.commit()
    return redirect("/groups")

@group_bp.route("/group_chat", methods=["POST"])
def group_chat():
    gid = request.form.get("group_id")
    uid = session.get("user_id")

    con = db()
    cur = con.cursor()

    cur.execute("SELECT group_name, created_by FROM groups WHERE id=?", (gid,))
    g = cur.fetchone()

    cur.execute("""
        SELECT gm.message, u.name as sender
        FROM group_messages gm
        JOIN users u ON u.id = gm.sender_id
        WHERE gm.group_id=?
    """, (gid,))
    messages = cur.fetchall()

    is_admin = (g["created_by"] == uid)

    return render_template("group_chat.html",
                           group_id=gid,
                           group_name=g["group_name"],
                           messages=messages,
                           is_admin=is_admin)

@group_bp.route("/send_group_message", methods=["POST"])
def send_group_message():
    gid = request.form.get("group_id")
    msg = request.form.get("message")
    uid = session.get("user_id")

    con = db()
    cur = con.cursor()
    cur.execute("INSERT INTO group_messages (group_id, sender_id, message) VALUES (?,?,?)",
                (gid, uid, msg))
    con.commit()
    return redirect("/groups")

@group_bp.route("/add_member", methods=["POST"])
def add_member():
    gid = request.form.get("group_id")
    user = request.form.get("username")

    con = db()
    cur = con.cursor()

    cur.execute("SELECT id FROM users WHERE name=?", (user,))
    u = cur.fetchone()
    if not u: return redirect("/groups")

    cur.execute("INSERT INTO group_members (group_id, user_id) VALUES (?,?)",
                (gid, u["id"]))
    con.commit()
    return redirect("/groups")

@group_bp.route("/remove_member", methods=["POST"])
def remove_member():
    gid = int(request.form.get("group_id"))
    user = request.form.get("username")

    con = db()
    cur = con.cursor()

    cur.execute("SELECT id FROM users WHERE name=?", (user,))
    u = cur.fetchone()
    if not u: return redirect("/groups")

    cur.execute("DELETE FROM group_members WHERE group_id=? AND user_id=?",
                (gid, u["id"]))
    con.commit()
    print('removed')
    return redirect("/groups")
