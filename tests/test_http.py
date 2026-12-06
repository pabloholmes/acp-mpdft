"""Cache em disco: só guarda 200, recupera de arquivo corrompido, invalida sob demanda."""
from acp_mpdft.http import Cliente


class Resp:
    def __init__(self, status, text):
        self.status_code, self.text, self.encoding, self.apparent_encoding = status, text, "utf-8", "utf-8"


def cliente(tmp_path, respostas):
    c = Cliente(cache_dir=tmp_path, pausa=0, tentativas=1)
    fila = list(respostas)
    c.sessao.request = lambda *a, **k: fila.pop(0)
    return c


def test_cache_guarda_200_e_nao_guarda_erro(tmp_path):
    c = cliente(tmp_path, [Resp(403, "bloqueado"), Resp(200, "ok"), ])
    assert c.get("http://x/a") == (403, "bloqueado")      # erro: não vai para o cache
    assert c.get("http://x/a") == (200, "ok")             # baixou de novo
    assert c.get("http://x/a") == (200, "ok")             # agora veio do cache (fila vazia)


def test_cache_corrompido_e_invalidacao(tmp_path):
    c = cliente(tmp_path, [Resp(200, "v1"), Resp(200, "v2"), Resp(200, "v3")])
    c.get("http://x/b")
    arq = c._chave("GET", "http://x/b", None)
    arq.write_text("{quebrado", encoding="utf-8")
    assert c.get("http://x/b") == (200, "v2")             # recuperou baixando de novo
    c.invalidar("GET", "http://x/b")
    assert c.get("http://x/b") == (200, "v3")
