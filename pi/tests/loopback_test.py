"""End-to-end loopback test over a pseudo-terminal, using the simulated panel."""
import glob, json, os, pty, select, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from preview import sample_cover, cover_png_b64

COVER = cover_png_b64(sample_cover())

def np(title, artist, status="playing", pos=0, duration=200):
    return (json.dumps({"type": "now_playing", "v": 1, "title": title, "artist": artist, "album": "Alb",
                        "source": "YouTube", "status": status, "position": pos, "duration": duration}) + "\n").encode()

def art(key, data):
    return (json.dumps({"type": "artwork", "v": 1, "key": key, "format": "png", "data": data}) + "\n").encode()

def refreshes(d):
    return sorted(glob.glob(os.path.join(d, "refresh_*.png")))

def main():
    master, slave = pty.openpty()
    slave_name = os.ttyname(slave)
    sim = tempfile.mkdtemp(prefix="np-sim-")
    cfg = os.path.join(sim, "config.ini")
    with open(cfg, "w") as f:
        f.write("[display]\ndriver = sim\nsim_dir = %s\nstate_dir = %s\n"
                "[timing]\ndisconnect_seconds = 6\nartwork_wait_seconds = 1.0\n"
                "[progress]\nupdate_seconds = 15\n"
                "[clock]\nafter_seconds = 120\n" % (sim, sim))
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "now_playing.py"), "--config", cfg, "--port", slave_name],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    results = []
    def check(name, cond):
        results.append((name, bool(cond)))
        print(("PASS " if cond else "FAIL ") + name)

    try:
        time.sleep(1.0)
        check("startup draws waiting screen", len(refreshes(sim)) == 1)

        os.write(master, b'{"type":"hello"}\n')
        r, _, _ = select.select([master], [], [], 3)
        reply = os.read(master, 1024) if r else b""
        check("hello reply", reply.startswith(b'{"type":"hello","device":"pi-now-playing","v":1}\n'))
        time.sleep(0.3)
        r, _, _ = select.select([master], [], [], 0)
        if r:
            os.read(master, 4096)
        time.sleep(0.5)
        n0 = len(refreshes(sim))

        # Track + artwork right after: expect one refresh
        os.write(master, np("Midnight City", "M83", pos=10))
        time.sleep(0.2)
        os.write(master, art("Midnight City|M83", COVER))
        time.sleep(1.0)
        n1 = len(refreshes(sim))
        check("track + artwork => single refresh (got %d)" % (n1 - n0), n1 - n0 == 1)

        # Heartbeats whose position follows playback should not redraw until
        # the bar cadence; a 15-second jump would look like a seek.
        for p in (11, 12, 13):
            os.write(master, np("Midnight City", "M83", pos=p))
            time.sleep(0.3)
        n2 = len(refreshes(sim))
        check("smooth heartbeats => no refresh yet", n2 == n1)

        # A seek jumps the bar immediately.
        os.write(master, np("Midnight City", "M83", pos=80))
        time.sleep(0.5)
        n_seek = len(refreshes(sim))
        check("seek => one refresh", n_seek - n2 == 1)

        # Pause freezes the bar at the current position.
        os.write(master, np("Midnight City", "M83", status="paused", pos=80))
        time.sleep(0.5)
        check("pause at same position => no extra refresh", len(refreshes(sim)) == n_seek)
        n2 = n_seek

        # New track, artwork null
        os.write(master, np("Bohemian Rhapsody", "Queen"))
        time.sleep(0.1)
        os.write(master, art("Bohemian Rhapsody|Queen", None))
        time.sleep(0.8)
        n3 = len(refreshes(sim))
        check("new track without artwork => one refresh", n3 - n2 == 1)
        latest = Image_open(os.path.join(sim, "latest.png"))

        # Stale artwork from previous track arrives late: must not change screen
        os.write(master, art("Midnight City|M83", COVER))
        time.sleep(0.5)
        check("late stale artwork ignored", len(refreshes(sim)) == n3)

        # New track whose artwork never arrives: drawn after artwork_wait
        os.write(master, np("Late Cover", "Someone"))
        time.sleep(0.5)
        check("waits for artwork before drawing", len(refreshes(sim)) == n3)
        time.sleep(1.2)
        n4 = len(refreshes(sim))
        check("draws after artwork wait expires", n4 - n3 == 1)
        os.write(master, art("Late Cover|Someone", COVER))
        time.sleep(0.6)
        n5 = len(refreshes(sim))
        check("late artwork for current track => one refresh", n5 - n4 == 1)

        # Stopped
        os.write(master, np("", "", status="stopped"))
        time.sleep(0.6)
        n6 = len(refreshes(sim))
        check("stopped => nothing playing screen", n6 - n5 == 1)

        # Silence -> disconnected after 6 s
        time.sleep(6.5)
        n7 = len(refreshes(sim))
        check("timeout => waiting screen", n7 - n6 == 1)
        time.sleep(1.0)
        check("waiting screen not redrawn repeatedly", len(refreshes(sim)) == n7)

        # Partial input split across writes, and garbage
        os.write(master, b"garbage line\n{\"type\":")
        time.sleep(0.2)
        os.write(master, b'\"hello\"}\n')
        r, _, _ = select.select([master], [], [], 3)
        reply = os.read(master, 1024) if r else b""
        check("split hello after garbage still answered",
              b'{"type":"hello","device":"pi-now-playing","v":1}\n' in reply)
    finally:
        proc.terminate()
        out = proc.communicate(timeout=10)[0].decode(errors="replace")
        print(out)
        os.close(master)
        os.close(slave)
    print("refresh files:", [os.path.basename(p) for p in refreshes(sim)])
    print("sim dir:", sim)
    failed = [n for n, ok in results if not ok]
    print("FAILED:" if failed else "ALL PASSED", failed)
    return 1 if failed else 0

def Image_open(p):
    from PIL import Image
    return Image.open(p)

if __name__ == "__main__":
    sys.exit(main())
