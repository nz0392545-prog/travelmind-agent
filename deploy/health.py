"""只检查本机回环监听和 Streamlit 的就绪响应，不访问外部服务。"""

import http.client
import subprocess
import time


def listeners(port=8501):
    rows = subprocess.check_output(["ss", "-H", "-lnt", "sport = :" + str(port)], text=True)
    return [line.split()[3] for line in rows.splitlines() if line.strip()]


def wait_ready(port=8501, timeout=35):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        addresses = listeners(port)
        if addresses and addresses != [f"127.0.0.1:{port}"]:
            raise RuntimeError("监听地址异常，需要检查回环绑定和端口占用。")
        if addresses:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            try:
                conn.request("GET", "/_stcore/health")
                response = conn.getresponse()
                if response.status == 200 and response.read(32).strip() == b"ok":
                    return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
        time.sleep(0.5)
    raise RuntimeError("等待本机网页就绪超时。")


if __name__ == "__main__":
    wait_ready()
    print("TravelMind 已就绪，仅监听 127.0.0.1:8501。")
