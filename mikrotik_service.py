import routeros_api

def connect_router(host, username, password, port=8728):
    connection = routeros_api.RouterOsApiPool(
        host,
        username=username,
        password=password,
        port=int(port),
        plaintext_login=True
    )
    return connection, connection.get_api()

def test_router(host, username, password, port=8728):
    conn, api = connect_router(host, username, password, port)
    try:
        resource = api.get_resource('/system/resource').get()[0]
        identity = api.get_resource('/system/identity').get()[0]
        return {
            "ok": True,
            "name": identity.get("name"),
            "board": resource.get("board-name"),
            "version": resource.get("version"),
            "cpu_load": resource.get("cpu-load"),
            "uptime": resource.get("uptime")
        }
    finally:
        conn.disconnect()

def create_hotspot_user(router_row, username, password, profile="default", limit_uptime=None):
    conn, api = connect_router(
        router_row["host"], router_row["username"], router_row["password"], router_row["api_port"]
    )
    try:
        hotspot_users = api.get_resource('/ip/hotspot/user')
        params = {
            "name": username,
            "password": password,
            "profile": profile
        }
        if limit_uptime:
            params["limit-uptime"] = limit_uptime
        hotspot_users.add(**params)
        return True
    finally:
        conn.disconnect()

def create_pppoe_user(router_row, username, password, profile="default"):
    conn, api = connect_router(
        router_row["host"], router_row["username"], router_row["password"], router_row["api_port"]
    )
    try:
        ppp_secrets = api.get_resource('/ppp/secret')
        ppp_secrets.add(
            name=username,
            password=password,
            service="pppoe",
            profile=profile
        )
        return True
    finally:
        conn.disconnect()

def delete_router_user(router_row, username, service_type):
    conn, api = connect_router(
        router_row["host"], router_row["username"], router_row["password"], router_row["api_port"]
    )
    try:
        if service_type == "hotspot":
            res = api.get_resource('/ip/hotspot/user')
            active = api.get_resource('/ip/hotspot/active')
            for s in active.get(user=username):
                active.remove(id=s["id"])
        else:
            res = api.get_resource('/ppp/secret')
            active = api.get_resource('/ppp/active')
            for s in active.get(name=username):
                active.remove(id=s["id"])

        for u in res.get(name=username):
            res.remove(id=u["id"])
        return True
    finally:
        conn.disconnect()

def disconnect_user(router_row, username, service_type):
    conn, api = connect_router(
        router_row["host"], router_row["username"], router_row["password"], router_row["api_port"]
    )
    try:
        if service_type == "hotspot":
            active = api.get_resource('/ip/hotspot/active')
            sessions = active.get(user=username)
        else:
            active = api.get_resource('/ppp/active')
            sessions = active.get(name=username)
        for s in sessions:
            active.remove(id=s["id"])
        return len(sessions)
    finally:
        conn.disconnect()
