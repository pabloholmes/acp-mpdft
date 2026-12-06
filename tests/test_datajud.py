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


def test_periodo_pelo_ano_do_numero():
    """Processo de 2005 migrado em 2018 fica fora de 2010-2020; um de 2012 migrado em 2021 fica dentro."""
    def h(i, num, data):
        return {"_id": str(i), "sort": [i], "_source": {"numeroProcesso": num, "grau": "G1",
                "classe": {"codigo": 65}, "dataAjuizamento": data}}
    pag = [[h(1, "01073726320058070001", "20180903000000"), h(2, "00102392320128070018", "20210827000000")]]
    procs, _, _ = datajud.buscar_por_classe(FakeDJ(pag, total=2), [65], desde="2010-01-01", ate="2020-12-31")
    assert [p["numero_processo"] for p in procs] == ["0010239-23.2012.8.07.0018"]
