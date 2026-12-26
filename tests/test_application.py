from . import client, wait_one_tick

#--------------------------------------------------------------------------------
# Test generic application features
#--------------------------------------------------------------------------------

def test_application_test(client):
    assert client.query("/live/test")

def test_application_get_version(client):
    rv = client.query("/live/application/get/version")
    assert len(rv) == 2 and rv[0] in (11, 12)

def test_application_error(client):
    client.send_message("/live/clip/get/color", (0, 10))
    response = client.await_message("/live/error")
    assert response[0] == "Error handling OSC message: Index out of range"

def test_application_error_sent_at_critical_log_level(client):
    client.send_message("/live/api/set/log_level", ("critical",))
    client.send_message("/live/clip/get/color", (0, 10))
    try:
        assert client.await_message("/live/error")
    finally:
        client.send_message("/live/api/set/log_level", ("warning",))
