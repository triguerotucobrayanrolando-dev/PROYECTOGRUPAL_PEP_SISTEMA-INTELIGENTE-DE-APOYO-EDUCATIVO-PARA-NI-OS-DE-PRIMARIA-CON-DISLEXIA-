"""Family notifications: SQLite inbox, periodic rules and optional TLS SMTP."""
import os
import json
import ssl
import smtplib
import logging
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

TZ = timezone(timedelta(hours=-4))  # Bolivia
DEFAULTS = dict(inactive=True, days=3, achievements=True, reinforcement=True, weekly=True, email=False)
TYPES = {'inactive':'inactive','achievement':'achievements','reinforcement':'reinforcement','weekly':'weekly'}

def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='seconds')

def date(value):
    try:
        d = datetime.fromisoformat(value)
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return datetime(1970, 1, 1, tzinfo=timezone.utc)

def init(con):
    con.executescript('''
    CREATE TABLE IF NOT EXISTS notification_preferences (
      child_id INTEGER PRIMARY KEY REFERENCES children(id) ON DELETE CASCADE,
      settings TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS family_notifications (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
      parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      kind TEXT NOT NULL, event_key TEXT NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL,
      created_at TEXT NOT NULL, read_at TEXT,
      email_status TEXT NOT NULL DEFAULT 'off', attempts INTEGER NOT NULL DEFAULT 0,
      next_attempt TEXT, UNIQUE(child_id,kind,event_key)
    );
    CREATE INDEX IF NOT EXISTS idx_notice_parent ON family_notifications(parent_id,id DESC);
    ''')

def settings(row):
    return {**DEFAULTS, **(json.loads(row['settings']) if row and row['settings'] else {})}

def validate(data):
    if set(data) != set(DEFAULTS): raise ValueError('Completa todas las preferencias.')
    if type(data['days']) is not int or data['days'] not in (1,3,5,7): raise ValueError('Selecciona 1, 3, 5 o 7 días.')
    if any(type(data[k]) is not bool for k in DEFAULTS if k != 'days'): raise ValueError('Preferencias no válidas.')
    return data

def smtp_config():
    host=os.getenv('LECTOAI_SMTP_HOST','').strip(); sender=os.getenv('LECTOAI_SMTP_FROM','').strip()
    if not host or not sender: return None
    mode=os.getenv('LECTOAI_SMTP_MODE','starttls').lower()
    if mode not in ('ssl','starttls'): return None
    try: port=int(os.getenv('LECTOAI_SMTP_PORT','465' if mode=='ssl' else '587'))
    except ValueError: return None
    user=os.getenv('LECTOAI_SMTP_USER',''); password=os.getenv('LECTOAI_SMTP_PASSWORD','')
    if bool(user)!=bool(password): return None
    return dict(host=host,sender=sender,mode=mode,port=port,user=user,password=password)

def add(con, child, prefs, kind, key, title, message, now, configured):
    status='pending' if prefs['email'] and configured else 'unconfigured' if prefs['email'] else 'off'
    con.execute('''INSERT OR IGNORE INTO family_notifications(child_id,parent_id,kind,event_key,title,message,created_at,email_status,next_attempt)
        VALUES(?,?,?,?,?,?,?,?,?)''',(child['id'],child['parent_id'],kind,key,title,message,iso(now),status,iso(now)))

def scan(db, skills, parent_id=None, now=None):
    now=now or datetime.now(timezone.utc)
    configured=bool(smtp_config()); names={s['id']:s['name'] for s in skills}
    local=now.astimezone(TZ); sunday=(local-timedelta(days=(local.weekday()+1)%7)).replace(hour=0,minute=0,second=0,microsecond=0)
    start=sunday-timedelta(days=7); recent=now-timedelta(days=7)
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        rows=con.execute('''SELECT c.id,c.parent_id,c.name,c.created_at,p.settings,p.updated_at FROM children c JOIN users u ON u.id=c.parent_id
          LEFT JOIN notification_preferences p ON p.child_id=c.id WHERE (? IS NULL OR c.parent_id=?)''',(parent_id,parent_id)).fetchall()
        for child in rows:
            pref=settings(child); cid=child['id']; name=child['name']; created=date(child['created_at'])
            activities=con.execute('SELECT * FROM activity_sessions WHERE child_id=?',(cid,)).fetchall()
            answer=con.execute('SELECT MAX(a.created_at) AS last FROM answers a JOIN activity_sessions s ON s.id=a.activity_session_id WHERE s.child_id=?',(cid,)).fetchone()['last']
            times=[created]+[date(r[k]) for r in activities for k in ('started_at','completed_at') if r[k]]
            if answer: times.append(date(answer))
            last=max(times); elapsed=max(0,(now-last).days)
            if pref['inactive'] and elapsed>=pref['days']:
                add(con,child,pref,'inactive',iso(last),'Una invitación a practicar',f'{name} lleva {elapsed} días sin registrar práctica. Cuando sea un buen momento, pueden explorar una aventura breve con Oli.',now,configured)
            finished=[r for r in activities if r['completed_at']]
            if pref['achievements']:
                for sid,label in names.items():
                    levels={r['level'] for r in finished if r['skill_id']==sid}
                    if {'basic','intermediate','advanced'} <= levels:
                        add(con,child,pref,'achievement',sid,'¡Un mundo explorado!',f'{name} completó los tres niveles de {label}. ¡Celebren su esfuerzo!',now,configured)
            if pref['reinforcement']:
                for sid,label in names.items():
                    rs=[r for r in finished if r['skill_id']==sid and date(r['completed_at'])>=recent]
                    if len(rs)>=2 and (sum(r['correct_answers'] for r in rs)/max(1,sum(r['total_questions'] for r in rs))<.7 or sum(r['hints_used']+r['retry_count'] for r in rs)>=3):
                        add(con,child,pref,'reinforcement',sunday.date().isoformat(),'Una sugerencia de Oli',f'{name} podría beneficiarse de volver a practicar {label} con calma y acompañamiento. Es una sugerencia de práctica, no un diagnóstico.',now,configured)
                        break
            if pref['weekly'] and created<sunday:
                rs=[r for r in finished if start<=date(r['completed_at']).astimezone(TZ)<sunday]
                points=sum(r['points_earned'] for r in rs); stars=sum(r['stars_earned'] for r in rs)
                add(con,child,pref,'weekly',sunday.date().isoformat(),'Resumen semanal',f'{name}: del {start:%d/%m} al {(sunday-timedelta(days=1)):%d/%m}, {len(rs)} actividades completadas, {points} puntos y {stars} estrellas. Cada pequeño paso cuenta.',now,configured)

def inbox(db, parent_id):
    with db() as con:
        rows=con.execute('SELECT c.id,c.name,p.settings FROM children c LEFT JOIN notification_preferences p ON p.child_id=c.id WHERE c.parent_id=? ORDER BY c.id',(parent_id,)).fetchall()
        notices=con.execute('''SELECT n.id,n.child_id,n.kind,n.title,n.message,n.created_at,n.read_at,n.email_status FROM family_notifications n JOIN children c ON c.id=n.child_id WHERE n.parent_id=? AND c.parent_id=? ORDER BY n.id DESC LIMIT 100''',(parent_id,parent_id)).fetchall()
        unread=con.execute('SELECT COUNT(*) FROM family_notifications n JOIN children c ON c.id=n.child_id WHERE n.parent_id=? AND c.parent_id=? AND n.read_at IS NULL',(parent_id,parent_id)).fetchone()[0]
        return dict(children=[dict(id=r['id'],name=r['name'],preferences=settings(r)) for r in rows], notifications=[dict(r) for r in notices], unread=unread, smtpConfigured=bool(smtp_config()))

def save(db,parent_id,child_id,prefs):
    validate(prefs)
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        if not con.execute('SELECT 1 FROM children WHERE id=? AND parent_id=?',(child_id,parent_id)).fetchone(): return False
        con.execute('INSERT INTO notification_preferences VALUES(?,?,?) ON CONFLICT(child_id) DO UPDATE SET settings=excluded.settings,updated_at=excluded.updated_at',(child_id,json.dumps(prefs),iso(datetime.now(timezone.utc))))
        for kind,key in TYPES.items():
            if not prefs['email'] or not prefs[key]:
                con.execute("UPDATE family_notifications SET email_status='off' WHERE child_id=? AND kind=? AND email_status='pending'",(child_id,kind))
    return True

def mark(db,parent_id,notice_id=None):
    with db() as con:
        cur=con.execute('''UPDATE family_notifications SET read_at=COALESCE(read_at,?) WHERE parent_id=? AND child_id IN (SELECT id FROM children WHERE parent_id=?) AND (? IS NULL OR id=?)''',(iso(datetime.now(timezone.utc)),parent_id,parent_id,notice_id,notice_id))
        return cur.rowcount

def send_mail(config,recipient):
    # No child name, activity result, or medical/educational detail outside the private portal.
    msg=EmailMessage(); msg['From']=config['sender']; msg['To']=recipient; msg['Subject']='LECTOAI FAMILIA: tienes un nuevo aviso'
    msg.set_content('Hola. Tienes una nueva notificación en tu panel privado de LECTOAI FAMILIA. Entra al sistema habitual para consultarla. Puedes cambiar tus preferencias de correo desde el panel.\n')
    ctx=ssl.create_default_context()
    if config['mode']=='ssl': client=smtplib.SMTP_SSL(config['host'],config['port'],timeout=10,context=ctx)
    else: client=smtplib.SMTP(config['host'],config['port'],timeout=10)
    with client as smtp:
        if config['mode']=='starttls': smtp.ehlo(); smtp.starttls(context=ctx); smtp.ehlo()
        if config['user']: smtp.login(config['user'],config['password'])
        smtp.send_message(msg)

def deliver(db):
    cfg=smtp_config()
    if not cfg: return
    now=datetime.now(timezone.utc)
    with db() as con:
        ids=[r[0] for r in con.execute("SELECT id FROM family_notifications WHERE email_status='pending' AND next_attempt<=? ORDER BY id LIMIT 20",(iso(now),))]
    for nid in ids:
        with db() as con:
            con.execute('BEGIN IMMEDIATE')
            r=con.execute('''SELECT n.*,u.email,p.settings FROM family_notifications n JOIN children c ON c.id=n.child_id AND c.parent_id=n.parent_id JOIN users u ON u.id=n.parent_id LEFT JOIN notification_preferences p ON p.child_id=n.child_id WHERE n.id=? AND n.email_status='pending' ''',(nid,)).fetchone()
            if not r: continue
            pref=settings(r)
            if not pref['email'] or not pref[TYPES[r['kind']]]:
                con.execute("UPDATE family_notifications SET email_status='off' WHERE id=?",(nid,)); continue
            # Claim before sending; a crash leaves an uncertain delivery, never blindly re-send it.
            con.execute("UPDATE family_notifications SET email_status='sending',attempts=attempts+1 WHERE id=?",(nid,))
        try: send_mail(cfg,r['email']); status='sent'
        except Exception as exc:
            logging.warning('LECTOAI SMTP failed (%s)',type(exc).__name__); status='failed'
        with db() as con:
            con.execute('UPDATE family_notifications SET email_status=? WHERE id=?',(status,nid))

def worker(db,skills,stop):
    while not stop.is_set():
        try: scan(db,skills); deliver(db)
        except Exception: logging.exception('Error al comprobar notificaciones')
        stop.wait(60)
