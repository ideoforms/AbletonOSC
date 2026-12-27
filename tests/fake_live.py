"""
Runs the unit tests without Ableton Live, so that they can run in GitHub Actions.

This stands in for the small part of Live's API that the tests use, with a set like Live's
default one: 4 tracks, 2 returns and 8 scenes. It can't tell whether something works in Live
itself, so please still run the tests in Live before opening a pull request.

    python3 tests/fake_live.py [pytest arguments]
"""
import contextlib
import importlib
import os
import re
import subprocess
import sys
import time
import types

class FakeObject:
    """
    An object with properties that can be read, set and listened to.
    As in Live, a property that doesn't exist raises an error.
    """
    def __init__(self, **properties):
        self.__dict__.update(properties, listeners={})

    def __setattr__(self, name, value):
        if name not in self.__dict__:
            raise AttributeError("%s has no property %s" % (type(self).__name__, name))
        changed = self.__dict__[name] != value
        self.__dict__[name] = value
        if changed:
            self.notify(name)

    def notify(self, name):
        for listener in list(self.listeners.get(name, [])):
            listener()

    def __getattr__(self, name):
        match = re.fullmatch("(add|remove)_(.+)_listener", name)
        if not match or match[2] not in self.__dict__:
            raise AttributeError("%s has no property %s" % (type(self).__name__, name))
        listeners = self.listeners.setdefault(match[2], [])
        return listeners.append if match[1] == "add" else listeners.remove

class FakeVector(list):
    def __getitem__(self, index):
        try:
            return super().__getitem__(index)
        except IndexError:
            raise IndexError("Index out of range")

class Parameter(FakeObject):
    def __init__(self, value):
        super().__init__(value=value)

class Clip(FakeObject):
    def __init__(self, slot, length, is_midi_clip):
        super().__init__(slot=slot, length=length, is_midi_clip=is_midi_clip, notes=[], name="", color=0,
                         gain=0.4, pitch_coarse=0, pitch_fine=0.0, is_playing=False, playing_position=0.0)

    def fire(self):
        self.slot.fire()

    def add_new_notes(self, notes):
        self.notes = sorted(self.notes + list(notes), key=lambda note: (note.pitch, note.start_time))

    def get_notes_extended(self, pitch, pitch_span, start, time_span):
        return [note for note in self.notes
                if pitch <= note.pitch < pitch + pitch_span and start <= note.start_time < start + time_span]

    def remove_notes_extended(self, *area):
        removed = self.get_notes_extended(*area)
        self.notes = [note for note in self.notes if note not in removed]

class ClipSlot(FakeObject):
    def __init__(self, track):
        super().__init__(track=track, clip=None, has_clip=False)

    def set_clip(self, clip):
        self.clip = clip
        self.has_clip = clip is not None

    def create_clip(self, length):
        if self.has_clip:
            raise RuntimeError("This clip slot already has a clip")
        self.set_clip(Clip(self, length, True))

    def delete_clip(self):
        if not self.has_clip:
            raise RuntimeError("Can not delete clip in empty clip slot.")
        if self.clip.is_playing:
            self.track.stop_all_clips()
        self.set_clip(None)

    def duplicate_clip_to(self, target):
        target.set_clip(Clip(target, self.clip.length, self.clip.is_midi_clip))
        target.clip.add_new_notes(self.clip.notes)

    def fire(self):
        if self.track.arm and not self.has_clip:
            self.set_clip(Clip(self, 1.0, False))
        if self.has_clip:
            self.clip.playing_position = 0.0
            self.track.play(self.track.clip_slots.index(self))
            song.is_playing = True

class Track(FakeObject):
    def __init__(self, name, num_scenes):
        mixer = FakeObject(volume=Parameter(0.85), panning=Parameter(0.0), sends=FakeVector([Parameter(0.0), Parameter(0.0)]))
        super().__init__(name=name, color=0, mute=False, solo=False, arm=False, playing_slot_index=-1,
                         devices=FakeVector(), mixer_device=mixer, clip_slots=FakeVector())
        self.clip_slots.extend(ClipSlot(self) for _ in range(num_scenes))

    def play(self, clip_index):
        for index, slot in enumerate(self.clip_slots):
            if slot.has_clip:
                slot.clip.is_playing = index == clip_index
        self.playing_slot_index = clip_index

    def stop_all_clips(self):
        self.play(-1)

class Song(FakeObject):
    def __init__(self):
        scenes = FakeVector(FakeObject(name="") for _ in range(8))
        tracks = FakeVector(Track(name, 8) for name in ("1-MIDI", "2-MIDI", "3-Audio", "4-Audio"))
        super().__init__(tracks=tracks, scenes=scenes, return_tracks=FakeVector([Track("A", 0), Track("B", 0)]),
                         master_track=Track("Main", 0), view=FakeObject(selected_track=tracks[0], selected_scene=scenes[0]),
                         is_playing=False, current_song_time=0.0, tempo=120.0, metronome=False,
                         arrangement_overdub=False, back_to_arranger=False, clip_trigger_quantization=4,
                         groove_amount=0.0, loop=False, loop_length=4.0, loop_start=0.0,
                         midi_recording_quantization=0, nudge_down=False, nudge_up=False,
                         punch_in=False, punch_out=False, record_mode=False, last_scene=None)

    def start_playing(self):
        self.current_song_time = 0.0
        self.is_playing = True

    def continue_playing(self):
        self.is_playing = True

    def stop_playing(self):
        self.is_playing = False

    def stop_all_clips(self):
        for track in self.tracks:
            track.stop_all_clips()

    def create_midi_track(self, index):
        self.tracks.insert(len(self.tracks) if index == -1 else index, Track("MIDI", len(self.scenes)))
        self.notify("tracks")

    def delete_track(self, index):
        del self.tracks[index]
        self.notify("tracks")

    def create_scene(self, index):
        index = len(self.scenes) if index == -1 else index
        self.scenes.insert(index, FakeObject(name=""))
        self.last_scene = index
        for track in self.tracks:
            track.clip_slots.insert(index, ClipSlot(track))
        self.notify("scenes")

    def delete_scene(self, index):
        for clips in [self.scenes] + [track.clip_slots for track in self.tracks]:
            del clips[index]
        self.notify("scenes")

    # Undo and redo only know about adding a scene
    def undo(self):
        self.delete_scene(self.last_scene)

    def redo(self):
        self.create_scene(self.last_scene)

    def duplicate_scene(self, index):
        self.create_scene(index + 1)
        for track in self.tracks:
            if track.clip_slots[index].has_clip:
                track.clip_slots[index].duplicate_clip_to(track.clip_slots[index + 1])

    def advance(self, seconds):
        if self.is_playing:
            beats = seconds * self.tempo / 60
            self.current_song_time += beats
            for track in self.tracks:
                for slot in track.clip_slots:
                    if slot.has_clip and slot.clip.is_playing:
                        slot.clip.playing_position = (slot.clip.playing_position + beats) % slot.clip.length

class ControlSurface:
    song = property(lambda self: song)

    def __init__(self, c_instance):
        self._c_instance = self
        self.scheduled = []

    def set_session_highlight(self, track_index, scene_index, num_tracks, num_scenes, include_return_tracks):
        pass

    def schedule_message(self, delay, callback):
        self.scheduled.append(callback)

    def show_message(self, message):
        print(message, flush=True)

    @contextlib.contextmanager
    def component_guard(self):
        yield

class Component:
    song = property(lambda self: song)

def add_module(name, **contents):
    module = types.ModuleType(name)
    module.__path__ = []
    module.__dict__.update(contents)
    sys.modules[name] = module

if __name__ == "__main__":
    song = Song()
    application = types.SimpleNamespace(get_major_version=lambda: 12, get_minor_version=lambda: 0, average_process_usage=0.0)
    add_module("Live",
               Application=types.SimpleNamespace(get_application=lambda: application),
               Clip=types.SimpleNamespace(MidiNoteSpecification=types.SimpleNamespace),
               DeviceParameter=types.SimpleNamespace(DeviceParameter=Parameter),
               Track=types.SimpleNamespace(Track=Track))
    add_module("ableton")
    add_module("ableton.v2")
    add_module("ableton.v2.control_surface", ControlSurface=ControlSurface)
    add_module("ableton.v2.control_surface.component", Component=Component)
    add_module("_Framework")
    add_module("_Framework.EncoderElement", EncoderElement=object)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.dirname(root))
    manager = importlib.import_module(os.path.basename(root)).create_instance(None)
    if not manager.handlers:
        sys.exit("AbletonOSC couldn't start. Is Live running?")

    tests = subprocess.Popen([sys.executable, "-m", "pytest"] + sys.argv[1:], cwd=root)
    then = time.monotonic()
    while tests.poll() is None:
        time.sleep(0.01)
        now = time.monotonic()
        song.advance(now - then)
        then = now
        scheduled, manager.scheduled = manager.scheduled, []
        for callback in scheduled:
            callback()
    sys.exit(tests.returncode)
