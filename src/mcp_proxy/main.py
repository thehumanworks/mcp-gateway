from dopplersdk import DopplerSDK
from fastmcp import FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server import create_proxy
from fastmcp.server.providers.proxy import ProxyClient

RADIUS_API_KEY = ""

transport = StreamableHttpTransport(
    url="https://radius.pi.dev/mcp",
    headers={"Authorization": f"Bearer {RADIUS_API_KEY}"},
)

backend = ProxyClient(transport, forward_incoming_headers=True)
proxy = create_proxy(backend)


def main():
    proxy.run()


if __name__ == "__main__":
    main()
