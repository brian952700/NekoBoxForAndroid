"""Controlled loopback probes for desktop Go helpers and SQLite contention."""
import os, sys, time, subprocess as sp, pathlib, sqlite3, tempfile, threading, statistics as stats

def report(line):
    print(line,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as out:
        print(line,file=out)

def sqlite_probe():
    with tempfile.TemporaryDirectory() as folder:
        for mode in ("TRUNCATE","WAL"):
            path=folder+"/"+mode+".sqlite"
            db=sqlite3.connect(path,timeout=10)
            assert db.execute("PRAGMA journal_mode="+mode).fetchone()[0].upper()==mode
            db.execute("CREATE TABLE nodes(id INTEGER PRIMARY KEY, ping INT, total INTEGER)")
            db.executemany("INSERT INTO nodes VALUES (?,0,0)",((i,) for i in range(1000)))
            db.commit()
            start=threading.Event()
            def writer():
                conn=sqlite3.connect(path,timeout=10)
                start.set()
                for i in range(160):
                    with conn:
                        conn.execute("UPDATE nodes SET total=total+1 WHERE id=?",(i,))
                conn.close()
            worker=threading.Thread(target=writer)
            worker.start()
            start.wait()
            times=[]
            for n in range(600):
                tick=time.perf_counter_ns()
                db.execute("SELECT * FROM nodes ORDER BY id LIMIT 20").fetchall()
                times.append((time.perf_counter_ns()-tick)/1000)
                time.sleep(.0001)
            worker.join()
            assert db.execute("SELECT sum(total) FROM nodes").fetchone()[0]==160
            assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            db.close()
            report(f"- SQLite {mode}, 160 commits and 600 reads, read P95 {sorted(times)[569]:.1f} us, max {max(times):.1f} us. Integrity OK.")

def test(name,cmd,port,url,expected):
    report(f"#### {name} · Linux loopback, 24 x 256 KiB per run")
    report("| GOMAXPROCS / GOMEMLIMIT / GOGC | MiB/s | CPU ms | Peak RSS KiB |")
    report("|---|---:|---:|---:|")
    options=[{},dict(GOMAXPROCS="2"),dict(GOMAXPROCS="3",GOMEMLIMIT="64MiB",GOGC="75")]
    if name=="Yamabiko":
        nofec=pathlib.Path(cmd[-1]).with_name("no-fec.toml")
        nofec.write_text(pathlib.Path(cmd[-1]).read_text().replace("[fec]\nenabled = true","[fec]\nenabled = false"))
        sp.run([cmd[0],"-check","-config",str(nofec)],check=True)
        options.append({"probe":"FEC off"})
    for opt in options+options[::-1]:
        args=cmd if "probe" not in opt else [*cmd[:-1],str(nofec)]
        proc=sp.Popen(args,stdout=sp.DEVNULL,stderr=sp.DEVNULL,env={**os.environ,**opt})
        try:
            time.sleep(1)
            assert proc.poll() is None
            req=["curl","--noproxy","","--socks5-hostname",f"127.0.0.1:{port}","-fsS","--max-time","12",url]
            def fetch():
                result=sp.check_output(req)
                assert len(result)==262144 and expected in result
            fetch()
            def cpu():
                ut,st=pathlib.Path(f"/proc/{proc.pid}/stat").read_text().split()[13:15]
                return (int(ut)+int(st))*1000/os.sysconf("SC_CLK_TCK")
            base=cpu()
            tick=time.monotonic()
            for i in range(24): fetch()
            elapsed=time.monotonic()-tick
            rss=pathlib.Path(f"/proc/{proc.pid}/status").read_text().split("VmHWM:")[1].split()[0]
            label=" / ".join(opt.values()) or "default"
            report(f"| {label} | {6/elapsed:.2f} | {cpu()-base:.0f} | {rss} |")
        finally:
            proc.terminate()
            try: proc.wait(4)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
if __name__=="__main__":
    sqlite_probe()
    test("Yamabiko",sys.argv[1:],10800,"http://203.0.113.5/",b"the page behind the exit.")
