import os

from dopplersdk import DopplerSDK
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server import create_proxy
from fastmcp.server.providers.proxy import ProxyClient

_doppler: DopplerSDK | None = None


def doppler() -> DopplerSDK:
    global _doppler
    if _doppler is None:
        _doppler = DopplerSDK()
        _doppler.set_access_token(os.environ["DOPPLER_TOKEN"])
    return _doppler


def secret(name: str, project: str, config: str) -> str:
    return doppler().secrets.get(name, config, project).value.raw


RADIUS_API_KEY = secret(
    "RADIUS_API_KEY",
    project=os.environ["DOPPLER_PROJECT"],
    config=os.environ["DOPPLER_CONFIG"],
)

transport = StreamableHttpTransport(
    url="https://radius.pi.dev/mcp",
    headers={"Authorization": f"Bearer {RADIUS_API_KEY}"} if RADIUS_API_KEY else {},
)

backend = ProxyClient(transport, forward_incoming_headers=True)
proxy = create_proxy(backend)


def main():
    proxy.run()


if __name__ == "__main__":
    main()
