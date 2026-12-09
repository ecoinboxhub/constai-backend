"""Workforce module tests: CRUD + multi-tenant isolation."""
import uuid as _uuid

import pytest

WORKER_PAYLOAD = {
    "first_name": "Chinedu",
    "last_name": "Okafor",
    "role": "Mason",
    "skills": "bricklaying, plastering",
}


@pytest.fixture(scope="function")
def other_company_headers(client, db_session):
    from app.core.security import create_access_token, get_password_hash
    from app.db.models.core import Company, User

    company = Company(
        name=f"Other Construction Co {_uuid.uuid4().hex[:8]}",
        industry="Construction",
        base_currency="NGN",
        contact_email="other@construction.com",
    )
    db_session.add(company)
    db_session.commit()

    user = User(
        username=f"other_{_uuid.uuid4().hex[:8]}@test.com",
        hashed_password=get_password_hash("password123"),
        role="admin",
        company_id=company.id,
    )
    db_session.add(user)
    db_session.commit()

    token = create_access_token(
        subject=str(user.id), role=user.role, company_id=company.id
    )
    return {"Authorization": f"Bearer {token}"}


class TestWorkforceCRUD:
    def test_create_worker(self, client, auth_headers):
        res = client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers)
        assert res.status_code == 200
        body = res.json()
        assert body["first_name"] == "Chinedu"
        assert body["last_name"] == "Okafor"
        assert body["role"] == "Mason"
        assert body["is_active"] is True

    def test_create_worker_requires_auth(self, client):
        res = client.post("/api/v1/workforce", json=WORKER_PAYLOAD)
        assert res.status_code in (401, 403)

    def test_list_workforce_returns_created(self, client, auth_headers):
        client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers)
        client.post(
            "/api/v1/workforce",
            json={"first_name": "Amina", "last_name": "Bello", "role": "Engineer"},
            headers=auth_headers,
        )
        res = client.get("/api/v1/workforce", headers=auth_headers)
        assert res.status_code == 200
        workers = res.json()
        assert len(workers) == 2
        roles = {w["role"] for w in workers}
        assert roles == {"Mason", "Engineer"}

    def test_get_single_worker(self, client, auth_headers):
        created = client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers).json()
        res = client.get(f"/api/v1/workforce/{created['id']}", headers=auth_headers)
        assert res.status_code == 200
        assert res.json()["id"] == created["id"]

    def test_update_worker(self, client, auth_headers):
        created = client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers).json()
        res = client.put(
            f"/api/v1/workforce/{created['id']}",
            json={**WORKER_PAYLOAD, "role": "Foreman"},
            headers=auth_headers,
        )
        assert res.status_code == 200
        assert res.json()["role"] == "Foreman"

    def test_delete_worker(self, client, auth_headers):
        created = client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers).json()
        res = client.delete(f"/api/v1/workforce/{created['id']}", headers=auth_headers)
        assert res.status_code == 200
        gone = client.get(f"/api/v1/workforce/{created['id']}", headers=auth_headers)
        assert gone.status_code == 404

    def test_get_missing_worker_404(self, client, auth_headers):
        res = client.get("/api/v1/workforce/999999", headers=auth_headers)
        assert res.status_code == 404


class TestWorkforceTenantIsolation:
    def test_other_company_cannot_read_worker(self, client, auth_headers, other_company_headers):
        created = client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers).json()
        res = client.get(
            f"/api/v1/workforce/{created['id']}", headers=other_company_headers
        )
        assert res.status_code == 404

    def test_other_company_cannot_update_worker(self, client, auth_headers, other_company_headers):
        created = client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers).json()
        res = client.put(
            f"/api/v1/workforce/{created['id']}",
            json={**WORKER_PAYLOAD, "role": "Hacked"},
            headers=other_company_headers,
        )
        assert res.status_code == 404

    def test_other_company_cannot_delete_worker(self, client, auth_headers, other_company_headers):
        created = client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers).json()
        res = client.delete(
            f"/api/v1/workforce/{created['id']}", headers=other_company_headers
        )
        assert res.status_code == 404
        still_there = client.get(
            f"/api/v1/workforce/{created['id']}", headers=auth_headers
        )
        assert still_there.status_code == 200

    def test_listing_is_scoped_to_own_company(self, client, auth_headers, other_company_headers):
        client.post("/api/v1/workforce", json=WORKER_PAYLOAD, headers=auth_headers)
        res_other = client.get("/api/v1/workforce", headers=other_company_headers)
        assert res_other.status_code == 200
        assert len(res_other.json()) == 0
