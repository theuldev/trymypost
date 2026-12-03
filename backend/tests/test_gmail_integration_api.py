def test_gmail_connection_status_is_explicitly_disconnected_without_setup(api_client):
    response = api_client.get("/api/v1/integrations/gmail")

    assert response.status_code == 200
    assert response.json() == {"connected": False, "email": None}
