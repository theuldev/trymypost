"""Testes de API do Candidate Profile (dados determinísticos).

Cobrem: perfil inexistente (GET devolve shape vazio estável), criação
(POST), atualização completa (PUT: substitui grupos) vs parcial (PATCH:
merge campo a campo), validações (email, telefone, URLs por host,
salário min<=max incluindo conflito em patch parcial, negativos),
campos opcionais, persistência entre requests e o contrato aninhado
esperado pela futura extensão. Também garantem que os endpoints usam só
o banco — sem RAG e sem LLM.
"""
API = "/api/v1"

FULL_PROFILE = {
    "personal": {
        "full_name": "Candidato Exemplo",
        "email": "candidato.exemplo@email.com",
        "phone": "+55 11 91234-5678",
        "city": "São Paulo",
        "state": "SP",
        "country": "Brasil",
    },
    "professional": {
        "desired_position": "Desenvolvedor Backend .NET",
        "salary_expectation": {"min": 7000, "max": 8000, "currency": "BRL"},
        "availability": "Imediato",
        "work_mode": "híbrido",
    },
    "links": {
        "linkedin": "https://www.linkedin.com/in/candidato-exemplo",
        "github": "https://github.com/candidato-exemplo",
        "portfolio": "https://blog.exemplo.com",
    },
    "education": [
        {
            "institution": "Universidade Exemplo",
            "degree": "Bacharelado",
            "field": "Ciência da Computação",
            "start_year": 2014,
            "end_year": 2018,
        }
    ],
}


class TestGetCandidateProfile:
    def test_perfil_inexistente_retorna_shape_vazio(self, api_client):
        """GET nunca 404: perfil inexistente vira um perfil vazio com
        nulls — shape estável para a extensão."""
        response = api_client.get(f"{API}/candidate-profile")
        assert response.status_code == 200
        data = response.json()
        assert data["personal"] == {
            "full_name": None, "email": None, "phone": None, "postal_code": None,
            "city": None, "state": None, "country": None,
        }
        assert data["professional"]["salary_expectation"] == {
            "min": None, "max": None, "currency": "BRL",
        }
        assert data["professional"]["desired_position"] is None
        assert data["links"] == {"linkedin": None, "github": None, "portfolio": None}
        assert data["education"] == []
        assert data["experiences"] == []
        assert data["projects"] == []
        assert data["skills"] == []
        assert data["id"]

    def test_get_e_deterministico_sem_rag_nem_llm(self, api_client, monkeypatch):
        """GET nunca toca RAG/LLM — qualquer chamada aos serviços falha
        o teste (garantia estrutural da separação)."""
        from trymypost_ai.application.rag import service as rag_service
        from trymypost_ai.application.services import llm_service

        async def fail_search(*args, **kwargs):
            raise AssertionError("GET do perfil não deve buscar no RAG")

        def fail_llm(*args, **kwargs):
            raise AssertionError("GET do perfil não deve criar LLM")

        monkeypatch.setattr(rag_service, "search", fail_search)
        monkeypatch.setattr(rag_service, "add_document", fail_search)
        monkeypatch.setattr(llm_service.LLMService, "create_llm", fail_llm)

        assert api_client.get(f"{API}/candidate-profile").status_code == 200

    def test_local_profile_history_and_settings_reads_do_not_use_providers(
        self, api_client, monkeypatch
    ):
        """Read-only local screens require SQLite only, even without internet."""
        from trymypost_ai.application.rag import service as rag_service
        from trymypost_ai.application.services import llm_service
        from trymypost_ai.integrations.search import search_service
        from trymypost_ai.integrations.image import image_service

        def fail_if_called(*args, **kwargs):
            raise AssertionError("Local read endpoint called an external provider")

        monkeypatch.setattr(llm_service.LLMService, "create_llm", fail_if_called)
        monkeypatch.setattr(rag_service, "search", fail_if_called)
        monkeypatch.setattr(search_service, "_tavily_search", fail_if_called)
        monkeypatch.setattr(image_service, "generate_image", fail_if_called)

        assert api_client.get(f"{API}/candidate-profile").status_code == 200
        assert api_client.get(f"{API}/history").status_code == 200
        assert api_client.get(f"{API}/settings").status_code == 200


class TestCreateAndUpdate:
    def test_profile_evidence_round_trip(self, api_client):
        evidence = {
            "experiences": [{"role": "Developer", "company": "Acme", "description": "Built APIs with Python", "technologies": ["Python"]}],
            "projects": [{"name": "Catalog", "description": "Search service", "technologies": ["Python"]}],
            "skills": ["Python", "SQL"],
        }
        response = api_client.put(f"{API}/candidate-profile", json=evidence)
        assert response.status_code == 200
        assert {key: response.json()[key] for key in evidence} == evidence
        assert {key: api_client.get(f"{API}/candidate-profile").json()[key] for key in evidence} == evidence
    def test_post_cria_perfil_completo(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json=FULL_PROFILE)
        assert response.status_code == 200
        data = response.json()
        assert data["personal"]["full_name"] == "Candidato Exemplo"
        assert data["personal"]["email"] == "candidato.exemplo@email.com"
        assert data["professional"]["salary_expectation"] == {
            "min": 7000, "max": 8000, "currency": "BRL",
        }
        assert data["links"]["github"] == "https://github.com/candidato-exemplo"
        assert data["education"][0]["institution"] == "Universidade Exemplo"

        # persistiu: GET devolve o mesmo perfil
        again = api_client.get(f"{API}/candidate-profile").json()
        assert again["personal"] == data["personal"]
        assert again["professional"] == data["professional"]

    def test_put_atualiza_substituindo_grupo_inteiro(self, api_client):
        api_client.post(f"{API}/candidate-profile", json=FULL_PROFILE)
        # PUT só com professional: substitui o grupo INTEIRO —
        # desired_position/availability/work_mode ausentes são limpos.
        response = api_client.put(f"{API}/candidate-profile", json={
            "professional": {
                "salary_expectation": {"min": 9000, "max": 10000},
            },
        })
        assert response.status_code == 200
        data = response.json()
        assert data["professional"]["salary_expectation"]["min"] == 9000
        assert data["professional"]["salary_expectation"]["currency"] == "BRL"
        assert data["professional"]["desired_position"] is None
        # grupos ausentes preservados
        assert data["personal"]["full_name"] == "Candidato Exemplo"
        assert data["links"]["linkedin"].startswith("https://linkedin.com") \
            or "linkedin.com" in data["links"]["linkedin"]

    def test_patch_merge_campos_especificos(self, api_client):
        api_client.post(f"{API}/candidate-profile", json=FULL_PROFILE)
        response = api_client.patch(f"{API}/candidate-profile", json={
            "professional": {
                "salary_expectation": {"min": 7000, "max": 8500, "currency": "BRL"},
            },
        })
        assert response.status_code == 200
        data = response.json()
        # apenas o que foi enviado mudou; o resto do grupo preservado
        assert data["professional"]["salary_expectation"]["max"] == 8500
        assert data["professional"]["desired_position"] == "Desenvolvedor Backend .NET"
        assert data["professional"]["availability"] == "Imediato"
        assert data["personal"]["full_name"] == "Candidato Exemplo"

    def test_patch_null_explicito_limpa_campo(self, api_client):
        api_client.post(f"{API}/candidate-profile", json=FULL_PROFILE)
        response = api_client.patch(f"{API}/candidate-profile", json={
            "personal": {"phone": None},
        })
        assert response.status_code == 200
        data = response.json()
        assert data["personal"]["phone"] is None
        # demais campos preservados
        assert data["personal"]["email"] == "candidato.exemplo@email.com"

    def test_patch_salario_parcial_preserva_lado_ausente(self, api_client):
        api_client.post(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": 7000, "max": 8000}},
        })
        response = api_client.patch(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": 7500}},
        })
        assert response.status_code == 200
        salary = response.json()["professional"]["salary_expectation"]
        assert salary == {"min": 7500, "max": 8000, "currency": "BRL"}

    def test_patch_min_maior_que_max_conflita_com_existente(self, api_client):
        api_client.post(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": 7000, "max": 8000}},
        })
        # patch de min acima do max preservado → resultado mesclado inválido
        response = api_client.patch(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": 9000}},
        })
        assert response.status_code == 422

    def test_patch_education_substitui_lista_inteira(self, api_client):
        api_client.post(f"{API}/candidate-profile", json=FULL_PROFILE)
        response = api_client.patch(f"{API}/candidate-profile", json={
            "education": [{"institution": "Escola Exemplo", "notes": "curso técnico"}],
        })
        assert response.status_code == 200
        education = response.json()["education"]
        assert len(education) == 1
        assert education[0]["institution"] == "Escola Exemplo"

    def test_campos_opcionais_ausentes(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "personal": {"full_name": "Só o Nome"},
        })
        assert response.status_code == 200
        data = response.json()
        assert data["personal"]["full_name"] == "Só o Nome"
        assert data["personal"]["email"] is None
        assert data["education"] == []


class TestValidations:
    def test_email_invalido(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "personal": {"email": "nao-e-email"},
        })
        assert response.status_code == 422

    def test_telefone_aceita_formatos_razoaveis(self, api_client):
        for phone in ["+55 11 91234-5678", "(11) 91234 5678", "11912345678"]:
            response = api_client.post(f"{API}/candidate-profile", json={
                "personal": {"phone": phone},
            })
            assert response.status_code == 200, phone
            assert response.json()["personal"]["phone"] == phone

    def test_telefone_invalido(self, api_client):
        for phone in ["abc", "123", "1" * 20]:
            response = api_client.post(f"{API}/candidate-profile", json={
                "personal": {"phone": phone},
            })
            assert response.status_code == 422, phone

    def test_urls_por_host(self, api_client):
        ok = {
            "linkedin": "https://www.linkedin.com/in/x",
            "github": "https://github.com/x",
            "portfolio": "https://meusite.com",
        }
        assert api_client.post(f"{API}/candidate-profile", json={"links": ok}).status_code == 200

        # linkedin fora do linkedin.com
        assert api_client.post(f"{API}/candidate-profile", json={
            "links": {"linkedin": "https://github.com/x"},
        }).status_code == 422
        # github fora do github.com
        assert api_client.post(f"{API}/candidate-profile", json={
            "links": {"github": "https://gitlab.com/x"},
        }).status_code == 422
        # portfólio precisa ser http(s), host livre
        assert api_client.post(f"{API}/candidate-profile", json={
            "links": {"portfolio": "ftp://exemplo.com"},
        }).status_code == 422
        assert api_client.post(f"{API}/candidate-profile", json={
            "links": {"portfolio": "sem protocolo"},
        }).status_code == 422

    def test_salario_min_maior_que_max(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": 9000, "max": 8000}},
        })
        assert response.status_code == 422

    def test_salario_negativo(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": -1}},
        })
        assert response.status_code == 422

    def test_salario_so_com_min(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": 7000}},
        })
        assert response.status_code == 200
        salary = response.json()["professional"]["salary_expectation"]
        assert salary == {"min": 7000, "max": None, "currency": "BRL"}

    def test_moeda_normalizada_e_obrigatoria_com_valor(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "professional": {"salary_expectation": {"min": 100, "currency": "usd"}},
        })
        assert response.status_code == 200
        assert response.json()["professional"]["salary_expectation"]["currency"] == "USD"

    def test_strings_vazias_viram_null(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "personal": {"full_name": "   ", "email": ""},
            "links": {"linkedin": ""},
        })
        assert response.status_code == 200
        data = response.json()
        assert data["personal"]["full_name"] is None
        assert data["personal"]["email"] is None
        assert data["links"]["linkedin"] is None

    def test_education_preserva_chaves_extras(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "education": [{"institution": "X", "custom_field": "valor livre"}],
        })
        assert response.status_code == 200
        education = response.json()["education"]
        assert education[0]["custom_field"] == "valor livre"

    def test_education_ano_invalido(self, api_client):
        response = api_client.post(f"{API}/candidate-profile", json={
            "education": [{"start_year": 1700}],
        })
        assert response.status_code == 422


class TestRegression:
    def test_endpoints_existentes_continuam(self, api_client):
        assert api_client.get(f"{API}/health").status_code == 200
        assert api_client.get(f"{API}/candidate-profile").status_code == 200
        assert api_client.get(f"{API}/jobs/history").status_code == 200
        assert api_client.get(f"{API}/rag/documents").status_code == 200

def test_profile_postal_code_and_resume_attachment(api_client, tmp_path, monkeypatch):
    import uuid
    from trymypost_ai.infrastructure import candidate_resume
    monkeypatch.setattr(candidate_resume, "APP_DATA_DIR", tmp_path)
    response = api_client.patch(f"{API}/candidate-profile", json={"personal": {"postal_code": "40140-110"}})
    assert response.status_code == 200
    assert response.json()["personal"]["postal_code"] == "40140-110"
    raw = b"%PDF-1.4\n" + b"resume" * 40000
    response = api_client.post(f"{API}/candidate-profile/resume", files={"file": ("resume.pdf", raw, "application/pdf")})
    assert response.status_code == 200
    metadata = response.json()["resume"]
    assert metadata["filename"] == "resume.pdf"
    assert metadata["size"] == len(raw)
    first = api_client.get(f"{API}/candidate-profile/resume", params={"resume_id": metadata["id"], "offset": 0})
    assert first.status_code == 200
    import base64
    chunk = first.json()
    second = api_client.get(f"{API}/candidate-profile/resume", params={"resume_id": metadata["id"], "offset": chunk["next_offset"]})
    assert base64.b64decode(chunk["data"]) + base64.b64decode(second.json()["data"]) == raw
    assert second.json()["next_offset"] == len(raw)
    assert api_client.get(f"{API}/candidate-profile/resume", params={"resume_id": str(uuid.uuid4()), "offset": 0}).status_code == 409
    assert api_client.post(f"{API}/candidate-profile/resume", files={"file": ("bad.pdf", b"not a pdf", "application/pdf")}).status_code == 422
    assert api_client.get(f"{API}/candidate-profile").json()["resume"] == metadata
    replacement = api_client.post(f"{API}/candidate-profile/resume", files={"file": ("new.pdf", b"%PDF-1.4\nnew", "application/pdf")})
    assert replacement.status_code == 200
    assert not (tmp_path / "private" / "candidate-resumes" / metadata["id"]).exists()

def test_reuse_registered_resume_as_pdf_without_reupload(api_client, test_db_path, tmp_path, monkeypatch):
    import sqlite3, base64, io
    from pypdf import PdfReader
    from trymypost_ai.infrastructure import candidate_resume
    monkeypatch.setattr(candidate_resume, "APP_DATA_DIR", tmp_path)
    api_client.get(f"{API}/candidate-profile")
    content = "Candidata Exemplo\nResumo Profissional\nExperiência com C# e aplicações web.\nFormação\nAnálise e Desenvolvimento de Sistemas"
    with sqlite3.connect(test_db_path) as db:
        db.execute("INSERT INTO rag_documents (id,title,content,chunk_count,embedding_model,vector_dim,source,user_id) VALUES (?,?,?,?,?,?,?,?)",
                   ("registered-resume","Currículo cadastrado",content,1,"test",3,"curriculum",api_client.user_id))
    response = api_client.post(f"{API}/candidate-profile/resume/from-document", json={"document_id":"registered-resume"})
    assert response.status_code == 200
    metadata = response.json()["resume"]
    assert metadata["source_document_id"] == "registered-resume"
    assert metadata["generated_from_text"] is True
    chunk = api_client.get(f"{API}/candidate-profile/resume",params={"resume_id":metadata["id"]}).json()
    reader = PdfReader(io.BytesIO(base64.b64decode(chunk["data"])))
    extracted = " ".join(page.extract_text() for page in reader.pages)
    assert "Experiência com C# e aplicações web." in extracted
    assert "Análise e Desenvolvimento de Sistemas" in extracted

def test_rag_upload_retains_original_for_candidate_attachment(api_client, test_db_path, tmp_path, monkeypatch):
    import sqlite3, json, io, base64
    from docx import Document
    from trymypost_ai.infrastructure import candidate_resume
    from trymypost_ai.application.rag import service as rag_service
    monkeypatch.setattr(candidate_resume, "APP_DATA_DIR", tmp_path)
    api_client.get(f"{API}/candidate-profile")
    document = Document()
    document.add_paragraph("Experiência profissional com desenvolvimento de aplicações.")
    output = io.BytesIO()
    document.save(output)
    raw = output.getvalue()

    async def add_original(title, content, app_settings=None, source=None, original_file=None):
        assert original_file is not None
        with sqlite3.connect(test_db_path) as db:
            db.execute("INSERT INTO rag_documents (id,title,content,chunk_count,embedding_model,vector_dim,source,original_file,user_id) VALUES (?,?,?,?,?,?,?,?,?)",
                       ("original-resume",title,content,1,"test",3,"curriculum",json.dumps(original_file),api_client.user_id))
        return {"id":"original-resume","title":title,"chunk_count":1,"source":"curriculum"}

    monkeypatch.setattr(rag_service, "add_document", add_original)
    response = api_client.post(f"{API}/rag/documents",data={"source":"curriculum"}, files={"file":("original.docx",raw,"application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert response.status_code == 200
    reused = api_client.post(f"{API}/candidate-profile/resume/from-document", json={"document_id":"original-resume"})
    assert reused.status_code == 200
    metadata = reused.json()["resume"]
    assert metadata["generated_from_text"] is False
    assert metadata["filename"] == "original.docx"
    chunk = api_client.get(f"{API}/candidate-profile/resume",params={"resume_id":metadata["id"]}).json()
    assert base64.b64decode(chunk["data"]) == raw
