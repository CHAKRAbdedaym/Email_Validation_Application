import socket
import socks

def test_smtp_proxy(proxy_host, proxy_port, proxy_user, proxy_pass, mx_host='alt1.aspmx.l.google.com', mx_port=25):
    
    proxy_type = socks.PROXY_TYPE_SOCKS5
    
    
    socks.set_default_proxy(proxy_type, proxy_host, proxy_port, True, proxy_user, proxy_pass)
    socket.socket = socks.socksocket
    
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(10)
        print(f"Trying to connect to {mx_host}:{mx_port} through proxy {proxy_host}:{proxy_port}")
        s.connect((mx_host, mx_port))
        print("Connection successful!")
        s.close()
    except Exception as e:
        print(f"Connection failed: {e}")

if __name__ == "__main__":
    test_smtp_proxy(
        proxy_host="38.154.227.167",
        proxy_port=5868,
        proxy_user="goqowncs",
        proxy_pass="k9zp7p3keg90"
    )
