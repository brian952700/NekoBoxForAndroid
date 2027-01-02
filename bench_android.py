"""A/B on one CI-only Android 16 AVD. All profiles and payloads are synthetic."""
from pathlib import Path
import time, xml.etree.ElementTree as ET, re, sqlite3, subprocess as sp
import socketserver, threading, os, contextlib, json
pkg='moe.nb4a.debug'
component=pkg+'/io.nekohasekai.sagernet.ui.MainActivity'
def adb(*args,timeout=90):
    return sp.check_output(["adb",*args],timeout=timeout,text=True).strip()
def shell(cmd): return adb('shell',cmd)
def save(name,value): Path('checks/'+name+'.txt').write_text(str(value))
def start():
    shell('am force-stop '+pkg)
    return shell('am start -W -n '+component)
def ui():
    for _ in range(3):
        shell("uiautomator dump /sdcard/state.xml")
        raw=shell('cat /sdcard/state.xml')
        if '<hierarchy' in raw:
            return list(ET.fromstring(raw).iter('node'))
    raise AssertionError('Missing hierarchy')
def label(n): return n.get('text') or n.get('content-desc') or ''
def match(nodes,name): return next((n for n in nodes if name in (n.get('text'),n.get('content-desc'))),None)
def coord(n):
    x,y,r,b=map(int,re.findall(r'\d+',n.get('bounds')))
    return 'input tap %d %d'%((x+r)//2,(y+b)//2)
def tap(nodes,name):
    n=match(nodes,name)
    assert n is not None,(name,list(filter(None,map(label,nodes)))[:35])
    shell(coord(n))
    time.sleep(1)
    return ui()
def cpu():
    result={}
    for name in (pkg,pkg+':bg'):
        pid=shell('pidof '+name).split()[0]
        ut,st=shell('cat /proc/'+pid+'/stat').split()[13:15]
        result[name]=int(ut)+int(st)
    return result
def database():
    assert shell('getprop ro.kernel.qemu')=='1' or shell('getprop ro.boot.qemu')=='1'
    assert shell('id -u')=='0'
    for base in ['/data/user/0','/data/user_de/0']:
        db=base+'/'+pkg+'/databases/sager_net.db'
        if shell('if test -s '+db+'; then echo yes; fi')=='yes':return db
    raise RuntimeError('test database missing')
@contextlib.contextmanager
def snapshot():
    # Transfer every available WAL sidecar with its database after the process exits.
    import tempfile
    shell('am force-stop '+pkg)
    db=database()
    with tempfile.TemporaryDirectory() as directory:
        host=Path(directory)/'bench.db'
        for suffix in ('','-wal','-shm'):
            if shell('if test -s '+db+suffix+'; then echo yes; fi')=='yes':
                adb('pull',db+suffix,str(host)+suffix)
        conn=sqlite3.connect(host)
        try:
            assert conn.execute('pragma integrity_check').fetchone()[0]=='ok'
            yield conn
            conn.commit()
            conn.execute('pragma wal_checkpoint(truncate)').fetchall()
        finally:conn.close()
        adb('push',str(host),'/data/local/tmp/bench.db')
        shell(f'cat /data/local/tmp/bench.db > {db}; for f in {db}-wal {db}-shm; do if test -e "$f"; then : > "$f"; fi; done')
def scroll(phase):
    with snapshot() as conn:
        assert conn.execute("select count(*) from proxy_entities").fetchone()[0]==1
        cols=','.join('"'+c[1]+'"' for c in conn.execute('pragma table_info(proxy_entities)') if c[1] not in ('id','uuid','userOrder'))
        conn.executemany(f"insert into proxy_entities (uuid,userOrder,{cols}) select ?,?,{cols} from proxy_entities order by id limit 1",((f'bench-{i}',i+100) for i in range(499)))
        assert conn.execute("select count(*) from proxy_entities").fetchone()[0]==500
        save('sqlite-'+phase,conn.execute('pragma journal_mode').fetchone())
    start()
    time.sleep(4)
    nodes=ui()
    shell(coord(next(n for n in nodes if n.get('content-desc')=='Nodes' and n.get('clickable')=='true')))
    time.sleep(3)
    rows=ui()
    assert sum(n.get('resource-id','').endswith('/node_menu') for n in rows)>=2, list(map(label,rows))
    for turn in range(3):
        shell('dumpsys gfxinfo '+pkg+' reset')
        shell(';'.join(['input swipe 510 1670 510 630 340; sleep .65','input swipe 510 630 510 1670 340; sleep .65']*3))
        time.sleep(1)
        result=shell('dumpsys gfxinfo '+pkg+' framestats')
        assert int(re.search(r"Total frames rendered: (\d+)",result)[1])>12
        save('list'+str(turn)+'-'+phase,result)
    with snapshot() as conn:
        conn.execute("delete from proxy_entities where uuid like 'bench-%'")
        assert conn.execute("select count(*) from proxy_entities").fetchone()[0]==1
    start()
    time.sleep(4)

# Private fixture. Never forward a socket or perform DNS. Only 192.0.2.42:18080
# can receive the 256 KiB marker, even if a different app contacts this listener.
class Local(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(6)
        read=self.rfile.read
        if read(1)!=b'\x05':return
        read(read(1)[0])
        self.request.sendall(b'\x05\x00')
        if read(3)!=b'\x05\x01\x00':return
        typ=read(1)
        if typ==b'\x01':ip='.'.join(map(str,read(4)))
        elif typ==b'\x03':ip=read(read(1)[0]).decode()
        else:return
        if (ip,int.from_bytes(read(2),'big'))!=('192.0.2.42',18080):return
        self.request.sendall(b'\x05\x00\x00\x01\x7f\x00\x00\x01\x1f\x90')
        if not self.rfile.readline().startswith(b'GET '):return
        while self.rfile.readline().strip():pass
        self.request.sendall(b'z'*262144)
        self.server.count+=1
        self.request.shutdown(1)

def fixture():
    srv=socketserver.ThreadingTCPServer(('127.0.0.1',0),Local)
    srv.count=0
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    adb('reverse','tcp:1088','tcp:'+str(srv.server_address[1]))
    return srv
def active(phase):
    srv=fixture()
    try:
        a=cpu()
        shell('input keyevent 223')
        time.sleep(2)
        shell('dumpsys power | grep -i Wakefulness > /sdcard/idle.txt || true')
        sleepState=shell('cat /sdcard/idle.txt')
        startTicks=cpu()
        time.sleep(36)
        idleTicks=cpu()
        port=adb("forward","tcp:0","tcp:2080")
        try:
            import socket
            with socket.create_connection(('127.0.0.1',int(port)),timeout=15) as conn:
                def read_exact(size):
                    buf=bytearray()
                    while len(buf)<size:
                        chunk=conn.recv(size-len(buf))
                        if not chunk:raise EOFError((len(buf),size))
                        buf.extend(chunk)
                    return buf
                conn.sendall(b"\x05\x01\x00")
                assert read_exact(2)==b"\x05\x00"
                conn.sendall(b'\x05\x01\x00\x01'+socket.inet_aton('192.0.2.42')+(18080).to_bytes(2,'big'))
                header=read_exact(4)
                assert header[:2]==b'\x05\x00',header
                read_exact({1:4,4:16}[header[3]]+2)
                conn.sendall(b'GET / HTTP/1.0\r\nHost: 192.0.2.42:18080\r\n\r\n')
                data=read_exact(262144)
                assert data==b'z'*262144, (len(data),srv.count)
        finally:
            adb('forward','--remove','tcp:'+port)
        save('off-'+phase,json.dumps(dict(clock=shell('getconf CLK_TCK'),before=a,state=sleepState,start=startTicks,end=idleTicks,sample_seconds=36,fixture_bytes=262144)))
    finally:
        shell('input keyevent 224; sleep 1; input keyevent 82')
        time.sleep(2)
        adb('reverse','--remove','tcp:1088')
        srv.shutdown()
        srv.server_close()
def cold(phase):
    times=[]
    for _ in range(4):
        run=start()
        times.append(int(re.search(r'TotalTime:\s*(\d+)',run)[1]))
        time.sleep(4)
    save('cold-'+phase,json.dumps(times))
    save('memory-'+phase,shell('dumpsys meminfo '+pkg))
def check_totals(phase):
    with snapshot() as conn:
        val=conn.execute('select tx,rx from proxy_entities order by id limit 1').fetchone()
        save('totals-'+phase,json.dumps(val))
        if phase=="after":
            prev=json.loads(Path('checks/totals-before.txt').read_text())
            assert val[1]-prev[1]>=262144,(prev,val)
        print('persisted',phase,val,flush=True)
        assert val[1]>=262144, val
    start()
    time.sleep(4)
