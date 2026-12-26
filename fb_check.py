"""Facebook token check: shows what FB_PAGE_TOKEN belongs to and whether it can
post to FB_PAGE_ID. Posts nothing and never prints the token.
Run:  python fb_check.py   (needs FB_PAGE_ID and FB_PAGE_TOKEN)"""
import json, os, urllib.error, urllib.parse, urllib.request

GRAPH = "https://graph.facebook.com/v21.0"
TOKEN, PAGE = os.environ.get("FB_PAGE_TOKEN", ""), os.environ.get("FB_PAGE_ID", "").strip()


def get(path, **params):
    url = f"{GRAPH}/{path}?" + urllib.parse.urlencode({**params, "access_token": TOKEN})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": json.loads(e.read().decode() or "{}").get("error", {})}


if not TOKEN or not PAGE:
    raise SystemExit("FB_PAGE_TOKEN and FB_PAGE_ID secrets must both be set.")
print(f"FB_PAGE_ID is {len(PAGE)} characters" + ("" if PAGE.isdigit() else " — NOT all digits: it should be the numeric Page ID"))
me = get("me", fields="id,name")
if "error" in me:
    raise SystemExit(f"Token is not valid: {me['error'].get('message')}")
print(f"The token belongs to: {me.get('name')} (id {me.get('id')})")
page = get(PAGE, fields="id,name,category")
print(f"FB_PAGE_ID points to: {page.get('name')} ({page.get('category') or 'no category: a personal profile, not a Page'})"
      if "error" not in page else f"FB_PAGE_ID lookup failed: {page['error'].get('message')}")
swap = get(PAGE, fields="access_token")
if swap.get("access_token"):
    print("OK: the token can get this Page's own token, so posting will work (publish code swaps it automatically).")
elif me.get("id") == PAGE:
    print("OK: this is a Page token for that Page. Posting should work if it has pages_manage_posts.")
else:
    pages = get("me/accounts", fields="id,name,tasks")
    if "error" in pages:
        print("MISMATCH: the token is not for FB_PAGE_ID. Get the token from that Page's me/accounts entry.")
    else:
        print("This is a USER token, not a Page token. Pages it manages (use one of these id's + its token):")
        for p in pages.get("data", []):
            print(f"  - {p['name']}: id {p['id']}, can post: {'CREATE_CONTENT' in p.get('tasks', [])}")
        if not pages.get("data"):
            print("  (none: the token lacks pages_show_list, or this account manages no Page)")
