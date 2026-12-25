from fastapi import Header


def device_id(x_device_id: str = Header(default="demo-device")) -> str:
    """Frontend generates a UUID once and stores it in localStorage. No login needed."""
    return x_device_id
