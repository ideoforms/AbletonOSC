from . import client, wait_one_tick, TICK_DURATION

def test_clip_slot_has_clip(client):
    assert client.query("/live/clip_slot/get/has_clip", (0, 0)) == (0, 0, False)
    client.send_message("/live/clip_slot/create_clip", (0, 0, 4.0))
    assert client.query("/live/clip_slot/get/has_clip", (0, 0)) == (0, 0, True)
    client.send_message("/live/clip_slot/delete_clip", (0, 0))

def test_clip_slot_duplicate(client):
    client.send_message("/live/clip_slot/create_clip", [0, 0, 4.0])
    client.send_message("/live/clip/get/notes", (0, 0))
    assert client.await_message("/live/clip/get/notes") == (0, 0)

    client.send_message("/live/clip/add/notes", (0, 0,
                                                 60, 0.0, 0.25, 64, False))

    client.send_message("/live/clip_slot/duplicate_clip_to", (0, 0, 0, 2))
    client.send_message("/live/clip/get/notes", (0, 2))
    assert client.await_message("/live/clip/get/notes") == (0, 2,
                                                            60, 0.0, 0.25, 64, False)

    client.send_message("/live/clip_slot/delete_clip", [0, 0])
    client.send_message("/live/clip_slot/delete_clip", [0, 2])

def test_clip_slot_property_listen(client):
    client.send_message("/live/clip_slot/start_listen/has_clip", (0, 0))
    assert client.await_message("/live/clip_slot/get/has_clip", TICK_DURATION * 2) == (0, 0, False)
    client.send_message("/live/clip_slot/create_clip", [0, 0, 4.0])
    assert client.await_message("/live/clip_slot/get/has_clip", TICK_DURATION * 2) == (0, 0, True)
    client.send_message("/live/clip_slot/delete_clip", [0, 0])
    assert client.await_message("/live/clip_slot/get/has_clip", TICK_DURATION * 2) == (0, 0, False)
    client.send_message("/live/clip_slot/stop_listen/has_clip", (0, 0))

#--------------------------------------------------------------------------------
# Test clip slot listeners - these belong to an index, not to a clip slot
#--------------------------------------------------------------------------------

def test_clip_slot_listeners_keep_index(client):
    def wait_for_scenes():
        client.query("/live/song/get/num_scenes", timeout=1.0)
        wait_one_tick()

    client.send_message("/live/clip_slot/create_clip", (0, 0, 4))
    has_clip = {}
    client.set_handler("/live/clip_slot/get/has_clip", lambda address, params: has_clip.update([params[1:]]))
    client.send_message("/live/clip_slot/start_listen/has_clip", (0, 0))
    client.send_message("/live/clip_slot/start_listen/has_clip", (0, 1))
    wait_one_tick()
    assert has_clip == {0: True, 1: False}

    client.send_message("/live/song/create_scene", (0,))
    wait_for_scenes()
    assert has_clip == {0: False, 1: True}

    client.send_message("/live/song/delete_scene", (0,))
    wait_for_scenes()
    assert has_clip == {0: True, 1: False}

    client.remove_handler("/live/clip_slot/get/has_clip")
    client.send_message("/live/clip_slot/stop_listen/has_clip", (0, 0))
    client.send_message("/live/clip_slot/stop_listen/has_clip", (0, 1))
    client.send_message("/live/clip_slot/delete_clip", (0, 0))
    wait_one_tick()
