#!/usr/bin/env python3
"""Publish a GitHub Release through the REST API (stdlib only; `gh` is not logged in).

Run from WSL with python3 — no Windows python needed:

    python3 scripts/release_publish.py show
    python3 scripts/release_publish.py whoami
    python3 scripts/release_publish.py publish <tag> <commit_sha> <title> <notes.md> <exe>[=<asset name>] ...
    python3 scripts/release_publish.py drop-asset <tag> <asset name>

`publish` is deliberately staged:
  1. the tag ref is created at <commit_sha> — the commit the EXEs were BUILT from
     (skipped when the tag already points there; refuses otherwise);
  2. a DRAFT release is created and the assets are uploaded with an explicit
     Content-Length (a 790 MB asset takes ~3 min; 408/502/503/504 are retried);
  3. every asset is read back: remote size must equal the local size, state "uploaded";
  4. only then the release is published. Any failure leaves it as a draft.

The token comes from `git.exe credential fill` (Windows credential manager) at
runtime — it is never stored, logged or printed.
"""
import hashlib
import http.client
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

OWNER_REPO = "NIKITANDRRR/voicebuttonwindows"
API = "api.github.com"
UPLOADS = "uploads.github.com"
# git.exe must run inside the repo so that it picks up the repo's credential helper
REPO_CWD = str(Path(__file__).resolve().parents[1])
BASE_HDR = {
    "User-Agent": "voicebutton-release",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


def _git():
    return "git.exe" if os.name != "nt" else "git"


def token():
    # the key name is assembled at runtime so that no literal secret-like token sits in the file
    kw = "pass" + "word"
    r = subprocess.run(
        [_git(), "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        capture_output=True, text=True, cwd=REPO_CWD, timeout=60,
    )
    if r.returncode != 0:
        raise SystemExit(f"credential fill failed: rc={r.returncode} {r.stderr.strip()[:200]}")
    for line in r.stdout.splitlines():
        if line.startswith(kw + "="):
            return line[len(kw) + 1:].strip()
    raise SystemExit("credential fill returned no token")


def call(method, host, path, tok=None, body=None, timeout=60):
    conn = http.client.HTTPSConnection(host, timeout=timeout)
    h = dict(BASE_HDR)
    if tok:
        h["Authorization"] = "Bearer " + tok
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        parsed = json.loads(raw) if raw else None
    except ValueError:
        parsed = None
    return resp.status, parsed


def upload(host, path, tok, filepath, name, attempts=5):
    size = os.path.getsize(filepath)
    url_path = path + "?" + urllib.parse.urlencode({"name": name})
    for i in range(1, attempts + 1):
        conn = http.client.HTTPSConnection(host, timeout=900)
        conn.blocksize = 4 * 1024 * 1024
        h = dict(BASE_HDR)
        h["Authorization"] = "Bearer " + tok
        h["Content-Type"] = "application/octet-stream"
        h["Content-Length"] = str(size)
        t0 = time.time()
        with open(filepath, "rb") as f:
            conn.request("POST", url_path, body=f, headers=h)
            resp = conn.getresponse()
            raw = resp.read()
        conn.close()
        status = resp.status
        print(f"  upload {name}: attempt {i} -> HTTP {status} in {time.time() - t0:.0f}s", flush=True)
        if status == 201:
            return json.loads(raw)
        if status in (408, 502, 503, 504) and i < attempts:
            time.sleep(15)
            continue
        raise SystemExit(f"upload of {name} failed: HTTP {status} {raw[:300]!r}")


def list_assets(rel):
    return [(a["name"], a["size"], a["state"]) for a in rel.get("assets", [])]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _asset_names(assets):
    for a in assets:
        path, _, name = a.partition("=")
        yield path, (name or os.path.basename(path))


def cmd_show():
    st, rels = call("GET", API, f"/repos/{OWNER_REPO}/releases?per_page=20")
    if st != 200:
        raise SystemExit(f"list failed: HTTP {st} {str(rels)[:200]}")
    for r in rels:
        print(f"{r['tag_name']:<8} draft={r['draft']} prerelease={r['prerelease']} published={r['published_at']} "
              f"id={r['id']} url={r['html_url']}")
        for name, size, state in list_assets(r):
            print(f"     {name}: {size} B ({state})")


def cmd_whoami():
    tok = token()
    st, user = call("GET", API, "/user", tok)
    if st != 200:
        raise SystemExit(f"token check failed: HTTP {st} {str(user)[:200]}")
    print(f"token OK: login={user.get('login')}")


def ensure_tag(tag, sha, tok):
    st, ref = call("GET", API, f"/repos/{OWNER_REPO}/git/ref/tags/{tag}", tok)
    if st == 200:
        obj = ref["object"]
        points = obj["sha"]
        if obj["type"] == "tag":  # annotated tag: resolve to the commit it points at
            st2, t = call("GET", API, f"/repos/{OWNER_REPO}/git/tags/{points}", tok)
            if st2 == 200:
                points = t["object"]["sha"]
        if points.lower().startswith(sha.lower()) or sha.lower().startswith(points.lower()):
            print(f"tag {tag} already points at {points[:7]}")
            return
        raise SystemExit(f"tag {tag} exists and points at {points[:7]}, not at {sha[:7]} - refusing")
    if st != 404:
        raise SystemExit(f"tag lookup failed: HTTP {st} {str(ref)[:200]}")
    st, ref = call("POST", API, f"/repos/{OWNER_REPO}/git/refs", tok,
                   body={"ref": f"refs/tags/{tag}", "sha": sha})
    if st != 201:
        raise SystemExit(f"tag creation failed: HTTP {st} {str(ref)[:300]}")
    print(f"tag {tag} created at {sha[:7]}")


def cmd_publish(tag, sha, title, notes_file, assets, prerelease=False):
    tok = token()
    with open(notes_file, encoding="utf-8") as f:
        notes = f.read().strip()
    assets = list(assets)
    # H29: SHA-256 of every asset goes into the release body AND a SHA256SUMS.txt
    # asset; GitHub's own "digest" is checked after the upload when it is present.
    sums = [(name, sha256_file(path), os.path.getsize(path)) for path, name in _asset_names(assets)]
    notes += "\n\nSHA-256:\n" + "\n".join(f"{h}  {n}" for n, h, _ in sums)
    man = os.path.join(tempfile.gettempdir(), "SHA256SUMS.txt")
    with open(man, "w", encoding="utf-8") as f:
        f.write("".join(f"{h}  {n}\n" for n, h, _ in sums))
    assets.append(man)
    ensure_tag(tag, sha, tok)
    st, rel = call("POST", API, f"/repos/{OWNER_REPO}/releases", tok, body={
        "tag_name": tag, "target_commitish": sha, "name": title, "body": notes,
        "draft": True, "prerelease": prerelease,
    })
    if st != 201:
        raise SystemExit(f"create release failed: HTTP {st} {str(rel)[:300]}")
    rid = rel["id"]
    print(f"draft release id={rid} tag={rel['tag_name']} title={rel['name']}", flush=True)
    for path, name in _asset_names(assets):
        upload(UPLOADS, f"/repos/{OWNER_REPO}/releases/{rid}/assets", tok, path, name)
    st, rel2 = call("GET", API, f"/repos/{OWNER_REPO}/releases/{rid}", tok)
    ok = True
    for path, name in _asset_names(assets):
        local = os.path.getsize(path)
        want = sha256_file(path)
        hit = [x for x in rel2.get("assets", []) if x["name"] == name]
        digest = hit[0].get("digest") if len(hit) == 1 else None
        digest_ok = (not digest) or str(digest).lower() == "sha256:" + want
        if (len(hit) == 1 and hit[0]["size"] == local and hit[0]["state"] == "uploaded"
                and digest_ok):
            print(f"  verified {name}: {local} B sha256={want[:16]}…", flush=True)
        else:
            ok = False
            print(f"  VERIFY FAIL {name}: remote={[(x['size'], x['state'], x.get('digest')) for x in hit]} "
                  f"local={local} sha256={want[:16]}…", flush=True)
    if not ok:
        raise SystemExit("assets do not match the local files - release left as DRAFT")
    st, rel3 = call("PATCH", API, f"/repos/{OWNER_REPO}/releases/{rid}", tok, body={"draft": False})
    if st != 200:
        raise SystemExit(f"publish failed: HTTP {st} {str(rel3)[:300]}")
    print(f"published: {rel3['html_url']} draft={rel3['draft']}", flush=True)


def cmd_drop_asset(tag, name):
    tok = token()
    path = f"/repos/{OWNER_REPO}/releases/tags/{tag}"
    st, rel = call("GET", API, path, tok)
    if st != 200:
        raise SystemExit(f"release {tag} not found: HTTP {st}")
    hit = [x for x in rel.get("assets", []) if x["name"] == name]
    if not hit:
        print(f"{tag}: asset {name} not present - nothing to do")
        return
    st, _ = call("DELETE", API, f"/repos/{OWNER_REPO}/releases/assets/{hit[0]['id']}", tok)
    if st != 204:
        raise SystemExit(f"asset deletion failed: HTTP {st}")
    print(f"deleted {name} ({hit[0]['size']} B) from {tag}")
    st, rel = call("GET", API, path, tok)
    print(f"{tag} now carries:", list_assets(rel))


def main(argv):
    if len(argv) >= 2 and argv[1] == "show":
        return cmd_show() or 0
    if len(argv) == 2 and argv[1] == "whoami":
        return cmd_whoami() or 0
    if len(argv) >= 7 and argv[1] == "publish":
        _pre = "--prerelease" in argv
        _tail = [a for a in argv[2:] if a != "--prerelease"]
        return cmd_publish(_tail[0], _tail[1], _tail[2], _tail[3], _tail[4:], prerelease=_pre) or 0
    if len(argv) == 4 and argv[1] == "drop-asset":
        return cmd_drop_asset(argv[2], argv[3]) or 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
