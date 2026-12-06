"""DataJud: devolve o parcial quando a API falha no meio e confere o total."""
from acp_mpdft import datajud


def _hit(i):
    return {"_id": str(i), "sort": [i], "_source": {
        "numeroProcesso": f"{i:07d}00201980700 01".replace(" ", ""), "grau": "G1",
        "classe": {"codigo": 65}, "dataAjuizamento": "20180101000000"}}


class FakeDJ:
    def __init__(self, paginas, falha_na=None, total=None):
        self.paginas, self.falha_na, self.n, self.total = paginas, falha_na, 0, total

    def post_json(self, url, corpo, headers=None, cachear=True):
        self.n += 1
        if self.falha_na == self.n:
            return 503, None, "indisponível"
        hits = self.paginas[self.n - 1] if self.n <= len(self.paginas) else []
        return 200, {"hits": {"total": {"value": self.total}, "hits": hits}}, ""


def test_completo():
    procs, _, conf = datajud.buscar_por_classe(FakeDJ([[_hit(1), _hit(2)], [_hit(3)]], total=3), [65])
    assert len(procs) == 3 and conf["completo"]


def test_falha_no_meio_devolve_parcial():
    procs, _, conf = datajud.buscar_por_classe(FakeDJ([[_hit(1), _hit(2)], [_hit(3)]], falha_na=2, total=3), [65])
    assert len(procs) == 2 and not conf["completo"] and "503" in conf["erro"]


def test_total_nao_bate():
    _, _, conf = datajud.buscar_por_classe(FakeDJ([[_hit(1)]], total=5), [65])
    assert not conf["completo"] and conf["total_informado"] == 5 and conf["documentos_lidos"] == 1
