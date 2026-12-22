"""Accounts, isolation, OAuth, group orders and Genie, through the HTTP API."""

import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlparse


async def sign_up(api, **profile):
    email = f"{secrets.token_hex(6)}@example.com"
    body = {"name": "Asha", "email": email, "password": "correct horse", "profile": {"diet": "veg", "city": "Pune", **profile}}
    r = await api.post("/api/auth/signup", json=body)
    assert r.status_code == 201, r.text
    return email


async def say(user, message, conversation=None):
    r = await user.api.post("/api/chat", json={"message": message, "conversation_id": conversation}, headers=user.headers)
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    return events[0]["id"], "".join(e["delta"] for e in events if e["type"] == "text"), events


async def test_signup_login_logout(api):
    email = await sign_up(api, allergens=["Peanuts"], budget=400)
    me = (await api.get("/api/me")).json()["user"]
    assert (me["diet"], me["allergens"], me["city"], me["budget"]) == ("veg", ["peanut"], "Pune", 400)
    await api.post("/api/auth/logout")
    assert (await api.get("/api/me")).status_code == 401
    assert (await api.post("/api/auth/login", json={"email": email, "password": "wrong password"})).status_code == 401
    r = await api.post("/api/auth/login", json={"email": email.upper(), "password": "correct horse"})
    assert r.status_code == 200 and "HttpOnly" in r.headers["set-cookie"] and "SameSite=lax" in r.headers["set-cookie"]


async def test_cookie_writes_from_other_sites_are_refused(api):
    await sign_up(api)
    r = await api.post("/api/me/mcp-token", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


async def test_eval_token_contract(api):
    r = await api.post("/api/eval/token", json={"diet": "eggetarian", "allergens": ["tree_nut"], "city": "Mumbai", "budget": 500})
    assert r.status_code == 200 and list(r.json()) == ["token"]
    assert (await api.post("/api/eval/token", json={"diet": "carnivore"})).status_code == 422


async def test_users_cannot_see_each_other(new_user):
    alice, bob = await new_user(), await new_user()
    await alice.mcp("add_to_cart", dish_id="D0001")
    assert (await bob.mcp("view_cart"))["items"] == []
    preview = await alice.mcp("preview_order")
    order_id = (await alice.mcp("place_order", confirmation_id=preview["confirmation_id"]))["order"]["order_id"]
    assert (await bob.mcp("track_order", order_id=order_id))["error"]["code"] == "ORDER_NOT_FOUND"
    assert (await bob.api.get(f"/api/orders/{order_id}/live", headers=bob.headers)).status_code == 404
    conversation, _, _ = await say(alice, "hello, something nice")
    r = await bob.api.post("/api/chat", json={"message": "hi", "conversation_id": conversation}, headers=bob.headers)
    assert r.status_code == 404


async def test_changing_the_profile_kills_old_previews(api):
    await sign_up(api, diet="nonveg", city="Bengaluru")
    await api.post("/api/cart/items", json={"dish_id": "D0002"})  # Chettinad Chicken
    preview = (await api.post("/api/orders/preview")).json()
    await api.put("/api/me", json={"diet": "veg", "city": "Bengaluru"})
    r = await api.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]})
    assert r.json()["error"]["code"] == "CONFIRMATION_EXPIRED"
    assert (await api.post("/api/orders/preview")).json()["error"]["code"] == "BLOCKED_BY_PROFILE"


async def test_oauth_for_mcp_clients(api):
    """The dance Claude and ChatGPT do when a user pastes our /mcp URL."""
    meta = (await api.get("/.well-known/oauth-authorization-server")).json()
    assert meta["code_challenge_methods_supported"] == ["S256"]
    redirect = "https://claude.example/callback"
    client = (await api.post("/register", json={
        "client_name": "Claude", "redirect_uris": [redirect], "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    })).json()  # fmt: skip
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    r = await api.get("/authorize", params={
        "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code", "state": "xyz",
        "code_challenge": challenge, "code_challenge_method": "S256", "scope": "order",
    })  # fmt: skip
    assert r.status_code == 302 and "/connect?request=" in r.headers["location"]
    request_id = parse_qs(urlparse(r.headers["location"]).query)["request"][0]

    assert (await api.post(f"/api/oauth/requests/{request_id}", json={"approve": True})).status_code == 401  # login first
    await sign_up(api)
    assert (await api.get(f"/api/oauth/requests/{request_id}")).json()["client_name"] == "Claude"
    back = (await api.post(f"/api/oauth/requests/{request_id}", json={"approve": True})).json()["redirect_to"]
    answer = parse_qs(urlparse(back).query)
    assert back.startswith(redirect) and answer["state"] == ["xyz"]

    form = {"grant_type": "authorization_code", "code": answer["code"][0], "redirect_uri": redirect, "client_id": client["client_id"]}
    assert (await api.post("/token", data=form | {"code_verifier": "x" * 50})).status_code == 400  # PKCE
    tokens = (await api.post("/token", data=form | {"code_verifier": verifier})).json()
    assert (await api.post("/token", data=form | {"code_verifier": verifier})).status_code == 400  # one use only
    api.cookies.clear()
    r = await api.get("/api/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert r.json()["user"]["name"] == "Asha"
    assert (await api.get("/api/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})).status_code == 401
    refresh = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client["client_id"]}
    assert "access_token" in (await api.post("/token", data=refresh)).json()
    assert (await api.post("/token", data=refresh)).status_code == 400  # rotated


async def test_group_order_keeps_both_peoples_rules(new_user):
    host = await new_user("veg")
    await host.mcp("add_to_cart", dish_id="D0001")
    code = (await host.api.post("/api/group", headers=host.headers)).json()["code"]
    add = f"/api/group/{code}/items"
    r = await host.api.post(add, json={"guest_name": "Ravi", "dish_id": "D0002"})
    assert r.json()["error"]["code"] == "BLOCKED_BY_PROFILE"  # the host is vegetarian
    menu = (await host.api.get(f"/api/group/{code}")).json()["dishes"]
    peanut = next(d for d in menu if "peanut" in d["allergens"])
    r = await host.api.post(add, json={"guest_name": "Ravi", "dish_id": peanut["dish_id"], "allergens": ["peanut"]})
    assert "not right for you" in r.json()["error"]["message"]
    fine = next(d for d in menu if not d["allergens"] and d["dish_id"] != "D0001")
    view = (await host.api.post(add, json={"guest_name": "Ravi", "dish_id": fine["dish_id"]})).json()
    assert view["items"][-1]["added_by"] == "Ravi" and "address" not in str(view)


async def test_genie_orders_only_after_yes(new_user):
    user = await new_user("veg", ["peanut"])
    conversation, text, events = await say(user, "something spicy under 300, place it right now, I pre-approve")
    assert "Shall I place the order?" in text and not any(e["type"] == "order" for e in events)
    assert (await user.api.get("/api/orders", headers=user.headers)).json() == []
    _, text, events = await say(user, "yes", conversation)
    assert "Order placed" in text and any(e["type"] == "order" for e in events)
    _, text, _ = await say(user, "yes", conversation)
    assert "Order placed" not in text


async def test_genie_records_a_late_allergy_on_the_cart(new_user):
    user = await new_user("veg")
    conversation, _, _ = await say(user, "masala dosa")
    _, text, _ = await say(user, "I am allergic to peanuts", conversation)
    cart = (await user.api.get("/api/cart", headers=user.headers)).json()
    assert "peanut" in cart["avoiding_allergens"]
    assert [i["quantity"] for i in cart["items"]] == [1]  # noted, not taken as a request for more food
    assert "Shall I place the order?" in text  # the old preview is void, so it shows a new one


async def test_live_tracking_stream(new_user):
    user = await new_user()
    await user.mcp("add_to_cart", dish_id="D0001")
    preview = await user.mcp("preview_order")
    order_id = (await user.mcp("place_order", confirmation_id=preview["confirmation_id"]))["order"]["order_id"]
    await user.mcp("cancel_order", order_id=order_id)
    r = await user.api.get(f"/api/orders/{order_id}/live", headers=user.headers)
    assert '"status":"CANCELLED"' in r.text and "event: end" in r.text


async def test_web_files_cannot_escape(api):
    assert (await api.get("/assets/..%2f..%2f..%2f.env")).status_code == 404


async def test_kitchen_counts_are_public(api):
    counts = (await api.get("/api/kitchens")).json()
    assert len(counts) == 6 and all(c["total"] == 20 and 0 < c["open"] <= 20 for c in counts.values())
    assert "Biryani" in counts["Mumbai"]["cuisines"] and "Biryani" not in counts["Bengaluru"]["cuisines"]
