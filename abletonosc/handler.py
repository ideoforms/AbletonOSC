from ableton.v2.control_surface.component import Component
from typing import Optional, Tuple, Any
import logging
import Live
from .osc_server import OSCServer

class AbletonOSCHandler(Component):
    def __init__(self, manager):
        super().__init__()

        self.logger = logging.getLogger("abletonosc")
        self.manager = manager
        self.osc_server: OSCServer = self.manager.osc_server
        self.init_api()
        self.listener_functions = {}
        self.listener_objects = {}
        self.listener_clients = {}
        self.class_identifier = None

    def init_api(self):
        pass

    def clear_api(self):
        self._clear_listeners()

    #--------------------------------------------------------------------------------
    # Generic callbacks
    #--------------------------------------------------------------------------------
    def _call_method(self, target, method, params: Optional[Tuple] = ()):
        self.logger.info("Calling method for %s: %s (params %s)" % (self.class_identifier, method, str(params)))
        getattr(target, method)(*params)

    def _set_property(self, target, prop, params: Tuple) -> None:
        self.logger.info("Setting property for %s: %s (new value %s)" % (self.class_identifier, prop, params[0]))
        setattr(target, prop, params[0])

    def _get_property(self, target, prop, params: Optional[Tuple] = ()) -> Tuple[Any]:
        try:
            value = getattr(target, prop)
        except RuntimeError:
            #--------------------------------------------------------------------------------
            # Gracefully handle errors, which may occur when querying parameters that don't apply
            # to a particular object (e.g. track.fold_state for a non-group track)
            #--------------------------------------------------------------------------------
            value = None
        self.logger.info("Getting property for %s: %s = %s" % (self.class_identifier, prop, value))
        return (value, *params)

    def _find_target(self, prop, params: Tuple):
        """
        Returns the object that the listener with these `params` should listen to now.
        Overridden by handlers whose `params` contain the index of a track or scene.
        """
        return self.listener_objects[(prop, params)]

    def _get_listener_property(self, target, prop) -> str:
        #--------------------------------------------------------------------------------
        # Mixer and device parameters are DeviceParameter objects, which are listened to
        # via their value property.
        #--------------------------------------------------------------------------------
        return "value" if isinstance(target, Live.DeviceParameter.DeviceParameter) else prop

    def _start_listen(self, target, prop, params: Optional[Tuple] = (), getter = None) -> None:
        """
        Start listening for the property named `prop` on the Live object `target`.
        `params` is typically a tuple containing the track/clip index.

        getter can be used for a customer getter when we're accessing native objects
        e.g. in view.py we don't return the selected_scene, but the selected_scene index.

        Args:
            target: 
            prop:
            params:
            getter:
        """
        listener_key = (prop, tuple(params))

        def property_changed_callback():
            if getter is None:
                target = self.listener_objects[listener_key]
                value = getattr(target, self._get_listener_property(target, prop))
            else:
                value = getter(params)
            if type(value) is not tuple:
                value = (value,)
            self.logger.info("Property %s changed of %s %s: %s" % (prop, self.class_identifier, str(params), value))
            osc_address = "/live/%s/get/%s" % (self.class_identifier, prop)
            self._send_to_clients(listener_key, osc_address, (*params, *value,))

        if listener_key in self.listener_functions:
            self._remove_listener(self.listener_objects.pop(listener_key), prop, self.listener_functions.pop(listener_key))

        self.logger.info("Adding listener for %s %s, property: %s" % (self.class_identifier, str(params), prop))
        self._add_listener(target, prop, property_changed_callback)
        self.listener_functions[listener_key] = property_changed_callback
        self.listener_objects[listener_key] = target
        self._add_client(listener_key)
        #--------------------------------------------------------------------------------
        # Immediately send the current value
        #--------------------------------------------------------------------------------
        property_changed_callback()

    def _stop_listen(self, target, prop, params: Optional[Tuple[Any]] = ()) -> None:
        listener_key = (prop, tuple(params))
        if listener_key in self.listener_functions:
            if self._remove_client(listener_key):
                return
            self.logger.info("Removing listener for %s %s, property %s" % (self.class_identifier, str(params), prop))
            self._remove_listener(self.listener_objects.pop(listener_key), prop, self.listener_functions.pop(listener_key))
        else:
            self.logger.warning("No listener function found for property: %s (%s)" % (prop, str(params)))

    #--------------------------------------------------------------------------------
    # Clients: each listener sends to all clients that have started it
    #--------------------------------------------------------------------------------
    def _add_client(self, listener_key) -> None:
        clients = self.listener_clients.setdefault(listener_key, [])
        if self.osc_server.client_addr not in clients:
            clients.append(self.osc_server.client_addr)

    def _remove_client(self, listener_key) -> bool:
        """
        Returns True if other clients are still listening.
        """
        clients = self.listener_clients.get(listener_key, [])
        if self.osc_server.client_addr in clients:
            clients.remove(self.osc_server.client_addr)
        return len(clients) > 0

    def _send_to_clients(self, listener_key, address, params: Tuple) -> None:
        for client_addr in self.listener_clients.get(listener_key, []):
            try:
                self.osc_server.send(address, params, client_addr)
            except OSError as e:
                # A client that can't be reached (e.g. a tablet that is asleep) mustn't stop the others
                self.logger.info("Couldn't send to %s: %s" % (client_addr, e))

    def _add_listener(self, target, prop, listener_function) -> None:
        getattr(target, "add_%s_listener" % self._get_listener_property(target, prop))(listener_function)

    def _remove_listener(self, target, prop, listener_function) -> None:
        try:
            getattr(target, "remove_%s_listener" % self._get_listener_property(target, prop))(listener_function)
        except Exception as e:
            #--------------------------------------------------------------------------------
            # This exception may be thrown when an observer is no longer connected --
            # e.g., when trying to stop listening for a clip property of a clip that has been deleted.
            # Ignore as it is benign.
            #--------------------------------------------------------------------------------
            self.logger.info("Exception whilst removing listener (likely benign): %s" % e)

    def move_listeners(self) -> None:
        """
        Called when tracks or scenes have been added, deleted or moved.

        A listener belongs to an index, not to the object that was there when it was started.
        Move each listener to the object that is at its index now, and send the new value.
        """
        for listener_key, listener_function in list(self.listener_functions.items()):
            prop, params = listener_key
            old_target = self.listener_objects[listener_key]
            try:
                target = self._find_target(prop, params)
            except IndexError:
                # Nothing at this index now. Keep the listener, in case there is again later (e.g. after an undo).
                target = None

            if target != old_target:
                self._remove_listener(old_target, prop, listener_function)
                self.listener_objects[listener_key] = target
                if target is not None:
                    try:
                        self._add_listener(target, prop, listener_function)
                        listener_function()
                    except Exception as e:
                        # Not all tracks have all properties, e.g. group tracks can't be armed
                        self.logger.warning("Couldn't listen for %s %s, property %s: %s" %
                                            (self.class_identifier, str(params), prop, e))

    def _clear_listeners(self):
        """
        Clears all listener functions, to prevent listeners continuing to report after a reload.
        """
        for listener_key, listener_function in self.listener_functions.items():
            self._remove_listener(self.listener_objects[listener_key], listener_key[0], listener_function)
        self.listener_functions.clear()
        self.listener_objects.clear()
        self.listener_clients.clear()
