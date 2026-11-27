import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import webview

webview.settings["ALLOW_DOWNLOADS"] = True

SERVER_URL = "http://127.0.0.1:8501"
STARTUP_TIMEOUT = 30


def obter_diretorio_projeto():
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent

    pasta_executavel = Path(sys.executable).resolve().parent
    for pasta in (pasta_executavel, *pasta_executavel.parents):
        if (pasta / "app.py").is_file() and (
            pasta / ".venv" / "Scripts" / "python.exe"
        ).is_file():
            return pasta
    return pasta_executavel


def aguardar_servidor(processo):
    limite = time.monotonic() + STARTUP_TIMEOUT
    while time.monotonic() < limite:
        if processo.poll() is not None:
            raise RuntimeError(
                f"O servidor Streamlit encerrou durante a inicialização "
                f"(código {processo.returncode})."
            )
        try:
            with urlopen(SERVER_URL, timeout=1):
                return
        except URLError:
            time.sleep(0.25)
    raise TimeoutError(
        f"O servidor Streamlit não iniciou em {STARTUP_TIMEOUT} segundos."
    )


def encerrar_servidor(processo):
    if processo.poll() is None:
        processo.terminate()
        try:
            processo.wait(timeout=5)
        except subprocess.TimeoutExpired:
            processo.kill()
            processo.wait()


def mostrar_erro(mensagem):
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, mensagem, "Confina+", 0x10)
    else:
        print(mensagem, file=sys.stderr)


def main():
    pasta_projeto = obter_diretorio_projeto()
    arquivo_app = pasta_projeto / "app.py"
    python_projeto = pasta_projeto / ".venv" / "Scripts" / "python.exe"
    python = python_projeto if getattr(sys, "frozen", False) else Path(sys.executable)

    if not arquivo_app.is_file():
        raise FileNotFoundError(f"Arquivo do sistema não encontrado: {arquivo_app}")
    if not python.is_file():
        raise FileNotFoundError(
            f"Python do projeto não encontrado: {python}. "
            "Mantenha a pasta .venv junto ao sistema."
        )

    arquivo_log = pasta_projeto / "confina_streamlit.log"
    with arquivo_log.open("a", encoding="utf-8") as log:
        processo = subprocess.Popen(
            [
                str(python),
                "-m",
                "streamlit",
                "run",
                str(arquivo_app),
                "--server.address=127.0.0.1",
                "--server.port=8501",
                "--server.headless=true",
            ],
            cwd=pasta_projeto,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    try:
        aguardar_servidor(processo)
        janela = webview.create_window(
            "Confina+",
            SERVER_URL,
            width=1400,
            height=900,
        )
        janela.events.closed += lambda: encerrar_servidor(processo)
        webview.start()
    finally:
        encerrar_servidor(processo)


if __name__ == "__main__":
    try:
        main()
    except (FileNotFoundError, RuntimeError, TimeoutError, OSError) as erro:
        mostrar_erro(
            f"Não foi possível iniciar o Confina+.\n\n{erro}\n\n"
            "Consulte o arquivo confina_streamlit.log para mais detalhes."
        )
