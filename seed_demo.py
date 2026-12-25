"""Create an optional, isolated demo database; never modifies the normal data file."""
import datetime as dt
from pathlib import Path
import server
server.DB=Path(__file__).resolve().parent/'data'/'demo.sqlite'
server.init()
def deadline(days): return (dt.date.today()+dt.timedelta(days=days)).isoformat()
with server.db() as c:
    if c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
        print('Demo already contains data. It was left unchanged.')
    else:
        ids={}
        for name,email,skills in [('Alex Morgan','alex@teamsync.demo','planning, backend, api'),('Maya Shah','maya@teamsync.demo','frontend, design, css'),('Dev Patel','dev@teamsync.demo','testing, database, git'),('Sam Lee','sam@teamsync.demo','research, documentation')]:
            i=server.uid();ids[name.split()[0]]=i;c.execute('INSERT INTO users VALUES(?,?,?,?,?,?)',(i,name,email,server.password_hash('DemoOnly123!'),skills,server.now()))
        p=server.uid()
        c.execute('INSERT INTO projects VALUES(?,?,?,?,?,?,?)',(p,'AWD Team Workspace','Ship the first version of our collaborative project intelligence platform.',deadline(12),ids['Alex'],server.now(),''))
        for k,v in ids.items(): c.execute('INSERT INTO members VALUES(?,?,?)',(p,v,'Owner' if k=='Alex' else 'Member'))
        items=[
            ('Design task board','Create a responsive Kanban layout.','Maya','High','Completed',-2),
            ('Build project API','Create project routes and membership checks.','Alex','High','Completed',-1),
            ('Implement private chat','Direct messages and project channel.','Alex','High','In Progress',1),
            ('Create insight widgets','Health score, deadlines and workload.','Maya','Medium','In Progress',3),
            ('Write access control tests','Validate that outsider cannot open project.','Dev','High','In Progress',-1),
            ('Organize demo slides','Prepare concise viva walkthrough.','Sam','Low','Pending',7),
            ('Draft meeting-to-task flow','Review extracted tasks before assignment.','Maya','Medium','Pending',5),
            ('Check mobile layout','Test phone and tablet widths.','Dev','Medium','Pending',4),
        ]
        for title,descr,assignee,pri,st,days in items:
            c.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)',(server.uid(),p,title,descr,ids[assignee],pri,st,deadline(days),server.now(),server.now() if st=='Completed' else None))
        for name,body in [('Alex','Let’s finish the core project and task workflow first.'),('Maya','The task board is ready; working on the intelligence widgets.'),('Dev','I will verify that team data stays inside its project.'),('Sam','I will prepare the project report and demonstration steps.')]:
            c.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(server.uid(),p,ids[name],None,body,server.now()))
        print('Created isolated demo data.')
print('Demo login: alex@teamsync.demo / DemoOnly123!')
