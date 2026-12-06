"""Cliente HTTP com cache em disco, pausa entre requisições e novas tentativas.

O cache guarda cada resposta bruta em dados/cache/, de modo que uma coleta
interrompida pode ser retomada sem baixar de novo o que já foi baixado.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path

import requests

log = logging.getLogger(__name__)

CONTATO = os.environ.get("ACP_CONTATO", "pesquisa academica - UnB/IPOL")
USER_AGENT = f"acp-mpdft/0.1 (coleta para pesquisa academica; contato: {CONTATO})"


class Cliente:
    def __init__(self, cache_dir: str | Path = "dados/cache", pausa: float = 1.0,
                 tentativas: int = 4, timeout: int = 60, usar_cache: bool = True):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.pausa = pausa
        self.tentativas = tentativas
        self.timeout = timeout
        self.usar_cache = usar_cache
        self.sessao = requests.Session()
        self.sessao.headers.update({"User-Agent": USER_AGENT,
                                    "Accept-Language": "pt-BR,pt;q=0.9"})
        self._ultima = 0.0

    # ------------------------------------------------------------------ cache
    def _chave(self, metodo: str, url: str, corpo: object | None) -> Path:
        bruto = metodo + " " + url + " " + json.dumps(corpo, sort_keys=True, ensure_ascii=False)
        h = hashlib.sha1(bruto.encode("utf-8")).hexdigest()
        return self.cache_dir / h[:2] / f"{h}.cache"

    def _esperar(self) -> None:
        falta = self.pausa - (time.monotonic() - self._ultima)
        if falta > 0:
            time.sleep(falta)
        self._ultima = time.monotonic()

    # --------------------------------------------------------------- pedidos
    def _pedir(self, metodo: str, url: str, *, json_corpo=None, headers=None,
               cachear: bool = True) -> tuple[int, str]:
        arq = self._chave(metodo, url, json_corpo)
        if self.usar_cache and cachear and arq.exists():
            try:
                dados = json.loads(arq.read_text(encoding="utf-8"))
                return dados["status"], dados["texto"]
            except (ValueError, KeyError):
                arq.unlink()  # arquivo corrompido: baixa de novo

        ultimo_erro: Exception | None = None
        for i in range(self.tentativas):
            self._esperar()
            try:
                r = self.sessao.request(metodo, url, json=json_corpo, headers=headers,
                                        timeout=self.timeout)
            except requests.RequestException as e:  # rede, timeout etc.
                ultimo_erro = e
                log.warning("Falha de rede em %s (tentativa %d): %s", url, i + 1, e)
                time.sleep(2 ** i * 3)
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                log.warning("HTTP %s em %s (tentativa %d)", r.status_code, url, i + 1)
                time.sleep(2 ** i * 5)
                ultimo_erro = RuntimeError(f"HTTP {r.status_code}")
                continue
            if r.encoding is None or r.encoding.lower() == "iso-8859-1":
                r.encoding = r.apparent_encoding or "utf-8"
            texto = r.text
            if cachear and r.status_code == 200:
                arq.parent.mkdir(parents=True, exist_ok=True)
                tmp = arq.with_suffix(".tmp")
                tmp.write_text(json.dumps({"url": url, "status": r.status_code, "texto": texto},
                                          ensure_ascii=False), encoding="utf-8")
                tmp.replace(arq)  # gravação atômica: nunca fica arquivo de cache pela metade
            return r.status_code, texto
        raise RuntimeError(f"Desisti de {url}: {ultimo_erro}")

    def invalidar(self, metodo: str, url: str, corpo: object | None = None) -> None:
        """Remove do cache uma resposta que se revelou inválida."""
        arq = self._chave(metodo, url, corpo)
        if arq.exists():
            arq.unlink()

    def get(self, url: str, **kw) -> tuple[int, str]:
        return self._pedir("GET", url, **kw)

    def post_json(self, url: str, corpo: dict, headers: dict | None = None,
                  cachear: bool = True) -> tuple[int, dict | None, str]:
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        status, texto = self._pedir("POST", url, json_corpo=corpo, headers=h, cachear=cachear)
        try:
            return status, json.loads(texto), texto
        except ValueError:
            return status, None, texto
