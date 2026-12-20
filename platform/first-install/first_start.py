#!/usr/bin/env python3
"""First installation only; no services started, no existing sites/config changed."""
import argparse, grp, hashlib, io, os, pwd, re, stat, subprocess, sys, tarfile
from pathlib import Path

REV = "a93c399365ced58c69b21adc60417a85969090f4"
TAR = "tt-pilot-site-" + REV + ".tar"
TAR_SUM = "2ddf5fbfc0afbf2b6d8e8603d8426600588a05954191c053a9e9a7dc9b605e18"
WHEEL = "gunicorn-27.0.1-py3-none-any.whl"
WHEEL_SUM = "378b26b9a38adcf4592f28828233c1716acc55e833ea06bf48719782efaa0d10"
B = "platform/billing/"
FILES = [B + s for s in ("pilot_identity.py", "private_pilot.py", "pilot_wsgi.py", "requirements-pilot-wsgi.txt",
         "tt-vpn-private-pilot.service", "pilot_nginx.conf", "web/pilot.html", "web/pilot.css", "web/pilot.js")]
APP, CFG = Path("/opt/tt-vpn-pilot"), Path("/etc/tt-vpn-pilot")
UNIT = Path("/etc/systemd/system/tt-vpn-private-pilot.service")
EDGE = Path("/etc/nginx/conf.d/tt-vpn-private-pilot.conf")
STATE = Path("/var/lib/tt-vpn-pilot")
SRC = Path(__file__).resolve().parent
env = {"PATH":"/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL":"C", "HOME":"/nonexistent", "PIP_CONFIG_FILE":"/dev/null"}

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def check_host(h):
    labels = h.split(".")
    require(2 <= len(labels) and len(h) <= 253 and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", l) for l in labels)
            and re.fullmatch(r"[a-z]{2,63}", labels[-1]) and labels[-1] not in {"localhost","local","internal","invalid","test","example","onion"},
            "Use an operator-approved, lowercase public DNS hostname, not an IP/URL")

def verified(name, digest):
    p = SRC / name
    require(not p.is_symlink() and p.is_file() and p.stat().st_size <= 8_000_000, "Missing or unexpected file: " + name)
    data = p.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, "Digest mismatch: " + name)
    return data

def read_payload(host):
    check_host(host)
    wheel = verified(WHEEL, WHEEL_SUM)
    with tarfile.open(fileobj=io.BytesIO(verified(TAR, TAR_SUM)), mode="r:") as tar:
        require(tar.getnames() == FILES + ["SOURCE_COMMIT","SHA256SUMS"], "Unexpected tar layout")
        require(all(m.isfile() and m.size <= 1_000_000 for m in tar), "Unexpected tar member")
        files = {m.name:tar.extractfile(m).read() for m in tar}
    require(files["SOURCE_COMMIT"] == (REV+"\n").encode(), "Source commit mismatch")
    files[WHEEL] = wheel
    u = files[B+"tt-vpn-private-pilot.service"].decode().replace("pilot.example.invalid", host)
    e = files[B+"pilot_nginx.conf"].decode().replace("pilot.example.invalid", host)
    e = e.replace("/etc/tt-pilot/edge-fullchain.pem",f"/etc/letsencrypt/live/{host}/fullchain.pem").replace("/etc/tt-pilot/edge-key.pem",f"/etc/letsencrypt/live/{host}/privkey.pem").replace("/etc/tt-pilot/backend-ca.pem", str(CFG/"backend-chain.pem"))
    files["tt-vpn-private-pilot.service"] = u.encode()
    files["edge.conf"] = e.encode()
    return files

def write_file(p, data, mode=0o644):
    with p.open("xb") as f:
        f.write(data)
        os.fchmod(f.fileno(),mode)

def populate(root, files):
    root.mkdir(mode=0o755)
    for name, data in files.items():
        dest = root/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_file(dest,data)

def run(*a, capture=False, data=None):
    return subprocess.run(a,check=True,env=env,input=data,stdout=subprocess.PIPE if capture else None).stdout

def install(host, files):
    require(os.geteuid()==0 and Path("/run/systemd/system").is_dir() and Path("/etc/os-release").exists() and
            any(t.strip('"')=="ubuntu" for t in (l[3:] for l in Path("/etc/os-release").read_text().splitlines() if l.startswith("ID="))), "Requires root on a dedicated Ubuntu systemd host")
    os.umask(0o022)
    paths = [APP, CFG, UNIT, EDGE, STATE, UNIT.parent/(UNIT.name+".d"), Path("/run/systemd/system")/UNIT.name,Path("/usr/lib/systemd/system")/UNIT.name]
    require(not any(os.path.lexists(p) for p in paths), "Existing pilot files or state: refusing first installation")
    for p in [APP.parent, CFG.parent, UNIT.parent, EDGE.parent, STATE.parent]:
        require(p.is_dir() and not p.is_symlink() and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022, "Untrusted system directory: "+str(p))
    acct = pwd.getpwnam("tt-vpn-pilot")
    require(acct.pw_uid != 0 and acct.pw_gid != 0 and grp.getgrnam("tt-vpn-pilot").gr_gid==acct.pw_gid and acct.pw_shell in ("/usr/sbin/nologin","/sbin/nologin","/bin/false"), "Dedicated non-login account required")
    # Use distro CA trust; never change it here and never turn off TLS checks.
    tls = Path("/etc/letsencrypt/live")/host
    chain, key = tls/"fullchain.pem", tls/"privkey.pem"
    for item in (chain,key):
        require(item.resolve().is_relative_to("/etc/letsencrypt") and item.is_file() and item.stat().st_uid==0, "Operator-managed local certificate/key required")
    require(not key.stat().st_mode & 0o077, "Private edge key must be owner-only")
    run("openssl","verify","-CAfile","/etc/ssl/certs/ca-certificates.crt","-purpose","sslserver","-verify_hostname",host,"-untrusted",chain,chain)
    certpub = run("openssl","x509","-in",chain,"-pubkey","-noout",capture=True)
    require(certpub == run("openssl","pkey","-in",key,"-passin","pass:","-pubout",capture=True), "Edge key does not match certificate")
    run("nginx","-t")
    populate(APP, files)
    run("/usr/bin/python3","-I","-m","venv",APP/"venv")
    run(APP/"venv/bin/python","-I","-m","pip","--isolated","--disable-pip-version-check","install","--no-index","--find-links",APP,
        "--only-binary=:all:","--require-hashes","--no-deps","-r", APP/(B+"requirements-pilot-wsgi.txt"))
    CFG.mkdir(mode=0o755)
    k,c = CFG/"backend-key.pem",CFG/"backend-chain.pem"
    run("openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","30","-subj","/CN=tt-pilot-backend.internal",
        "-addext","subjectAltName=DNS:tt-pilot-backend.internal","-keyout",k,"-out",c)
    k.chmod(0o600); os.chown(k,acct.pw_uid,acct.pw_gid)
    run("systemd-analyze","verify",APP/UNIT.name)
    write_file(UNIT,files[UNIT.name])
    print("Installed STOPPED. No listener, service reload, or Nginx publish action was requested. See FIRST-START.md.")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command",choices=["prepare","install-stopped"])
    ap.add_argument("--approved-host",required=True)
    ap.add_argument("--new-dir",type=Path)
    a=ap.parse_args()
    require((a.command=="prepare") == (a.new_dir is not None),"Use --new-dir only with prepare")
    files=read_payload(a.approved_host)
    if a.command=="prepare":
        populate(a.new_dir,files)
        print("Prepared in a new directory only. No system changes or keys generated.")
    else:
        install(a.approved_host,files)

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as e:
        sys.exit("STOP: "+str(e))
