from gui.main_window import MainWindowMixin
from gui.dashboard import DashboardMixin
from gui.button_mapping import ButtonMappingMixin
from gui.profiles import ProfilesMixin
from gui.controller import ControllerMixin

class ControllerApp(MainWindowMixin, DashboardMixin, ButtonMappingMixin, ProfilesMixin, ControllerMixin):
    """AJAZZ Controller GUI assembled from focused UI/worker mixins."""
    pass
