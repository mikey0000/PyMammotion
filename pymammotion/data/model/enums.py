from enum import Enum, IntEnum

from pymammotion.utility.enum_base import UnknownTolerantIntEnum


class ConnectionPreference(Enum):
    """Enum for connection preference."""

    ANY = 0
    WIFI = 1
    BLUETOOTH = 2
    PREFER_WIFI = 3
    PREFER_BLUETOOTH = 4


class PositionMode(Enum):
    """RTK position fix quality mode reported by the mower."""

    FIX = 0
    SINGLE = 1
    FLOAT = 2
    NONE = 3
    UNKNOWN = 4

    @staticmethod
    def from_value(value: int) -> "PositionMode":
        """Return the PositionMode enum member corresponding to the given integer value."""
        if value == 0:
            return PositionMode.FIX
        if value == 1:
            return PositionMode.SINGLE
        if value == 2:
            return PositionMode.FLOAT
        if value == 3:
            return PositionMode.NONE
        return PositionMode.UNKNOWN

    def __str__(self) -> str:
        if self == PositionMode.FIX:
            return "Fix"
        if self == PositionMode.SINGLE:
            return "Single"
        if self == PositionMode.FLOAT:
            return "Float"
        if self == PositionMode.NONE:
            return "None"
        return "-"


class RTKStatus(Enum):
    """Overall RTK positioning status of the mower."""

    NONE = 0
    SINGLE = 1
    FIX = 4
    FLOAT = 5
    UNKNOWN = 6

    @staticmethod
    def from_value(value: int) -> "RTKStatus":
        """Return the RTKStatus enum member corresponding to the given integer value."""
        if value == 0:
            return RTKStatus.NONE
        if value in (1, 2):
            return RTKStatus.SINGLE
        if value == 4:
            return RTKStatus.FIX
        if value == 5:
            return RTKStatus.FLOAT
        return RTKStatus.UNKNOWN

    def __str__(self) -> str:
        if self == RTKStatus.NONE:
            return "None"
        if self == RTKStatus.SINGLE:
            return "Single"
        if self == RTKStatus.FIX:
            return "Fix"
        if self == RTKStatus.FLOAT:
            return "Float"
        return "Unknown"


class RtkSwitchMode(IntEnum):
    """RTK correction delivery channel.

    Source: proto rtk_used_type enum / APK NetRtkChannelBean.rtkSwitch.
    Stored in rpt_rtk.mqtt_rtk_info.rtk_switch.
    """

    LORA = 0  # LoRa radio link directly to a paired base station
    INTERNET = 1  # Internet NTRIP stream
    NRTK = 2  # Network RTK (virtual reference station)
    NRTK_BOX = 3  # iNavi RTK Box correction source


class SimCardStatus(IntEnum):
    """SIM card state.

    Source: proto sim_card_sta enum / APK Net4GRspBean.simCardSta.
    """

    SIM_NONE = 0  # No SIM slot / module absent
    SIM_NO_CARD = 1  # SIM slot present but no card inserted
    SIM_INVALID = 2  # Card inserted but not readable
    SIM_INPUT_PIN = 3  # Waiting for PIN entry
    SIM_INPUT_PUK = 4  # Waiting for PUK entry (PIN locked)
    SIM_OK = 5  # SIM ready and registered


class MnetLinkType(IntEnum):
    """Cellular network generation.

    Source: proto mnet_link_type enum.
    """

    NONE = 0
    LINK_2G = 1
    LINK_3G = 2
    LINK_4G = 3
    LINK_5G = 4


class FuseLocalizationStatus(UnknownTolerantIntEnum):
    """Fused localisation state: ``rpt_dev_status.vslam_status`` bits 8-15, the value the app displays.

    Source: APK ``DeviceConstant.FusedLocalizationStatus``.  The app also tests 5 in one
    gate without naming it, so 5 is left to UNKNOWN.
    """

    UNKNOWN = -1  # the app's value before any report
    NO_POSE = 0  # kNoPose
    RTK_FIXED = 1  # kRTKFixed; a LiDAR device's "LiDAR Positioning: Good"
    RTK_EXTENDED_VISION = 2  # kRTkExtended
    VISION_EXTENDED = 3  # kVisionExtended
    VISION_EXTENDED_FAILED = 4  # kVisionExtendedFailed; the app treats it as no pose


class WorkInterruptType(IntEnum):
    """Work task interrupt / stop reason.

    Source: APK DeviceConstant.java TaskInterruptType interface.
    Sent in WorkReportInfoAck.interrupt_flag (stored as int).
    """

    INITIAL = -1
    NONE = 0
    PAUSING_BY_MANUAL = 1
    CHASSIS_LOCKED_BY_MANUAL = 2
    BLADE_STUCK_BY_MANUAL = 3
    STUCK_BY_MANUAL = 4
    OUT_OF_BOUNDARY_BY_MANUAL = 5
    CHARGE_OR_DOCK_BY_MANUAL = 6
    BAD_LOCALIZATION_AUTO = 7
    LOW_BATTERY_AUTO = 8
    BUMPER_DISCONNECT = 9
    PAUSE_LOW_BATTERY_AUTO = 10
    ASSIGNED_PERCENTAGE_COMPLETE = 11
    FORECAST_POWER_OFF_MANUALLY = 12
    FORECAST_POSITIONING_AUTO = 13
    FORECAST_LOW_BATTERY_MANUALLY = 14
    FORECAST_PAUSING_MANUALLY = 15
    FORECAST_POSITIONING_AUTO_16 = 16
    FORECAST_CONTINUE_TIME = 18
    FORECAST_CONTINUE_TIME_BY_MANUAL = 19
    BLADE_STUCK_BY_MANUAL_NEW = 20
    STUCK_BY_MANUAL_NEW = 21


class IotConnectionStatus(IntEnum):
    """IoT cloud connection state.

    Source: proto rpt_connect_status.iot_con_status field.
    """

    OFFLINE = 0
    ONLINE = 1
    RESET = 2


class TaskAreaStatus(UnknownTolerantIntEnum):
    """Per-zone status within a work task session.

    Stored as the value in WorkTaskEvent.hash_area_map (dict[zone_hash, TaskAreaStatus]).
    Populated from system_update_buf when buf_type == 4 (task area progress buffer).

    Source: APK comments (Chinese) extracted from device update buffer parsing.
    """

    UNKNOWN = -1  # Unmodelled status code (newer firmware) — see UnknownTolerantIntEnum
    NOT_STARTED = 0  # Zone selected but mowing has not yet begun
    WAITING = 1  # Zone selected, queued behind another zone (选中未割)
    MOWING = 2  # Zone currently being mowed (选中正在割)
    COMPLETE = 3  # Zone finished (区域完成)
    ABORTED = 5  # Zone skipped or aborted


class SensorCheckState(IntEnum):
    """3-bit sensor health/obstacle state packed into DeviceData.sensor_status.

    Each sensor occupies 3 bits in the sensor_status long field.  The app's
    self-check screen (SelfCheckFragment.setCheckState) uses exactly these
    three display states; values 3-7 are all treated as ERROR by the app.

    Source: SelfCheckFragment.java setCheckState() + MACarDataManager.java
    碰撞杆状态 / 超声打印 log messages.
    """

    OK = 0  # Sensor healthy / clear (green ✓ in self-check)
    WARNING = 1  # Degraded / ignored (yellow ⚠ in self-check)
    ERROR = 2  # Fault or obstacle detected (red ✗ in self-check); values 3-7 also map here


class BladeState(IntEnum):
    """3-bit blade/cutter-disc state packed into DeviceData.sensor_status bits 9-11.

    Source: MACarDataManager.java "刀盘逻辑" (cutter-disc logic) + KnifeStateEvent.
    """

    OFF = 0  # Blade not rotating
    ON = 1  # Blade active / rotating


class CollectorState(IntEnum):
    """3-bit grass-collector state packed into DeviceData.sensor_status bits 24-26.

    The app's ``colloctState``.  It stops collection and shows the upload-failed
    warning for anything above COLLECTING, so values 3-7 also map to FAULT.

    Source: MACarDataManager.java ``(sensorStatus >> 24) & 7`` +
    MapManualActivityNew.java lambda$initCarWorkState$7.
    """

    IDLE = 0  # Collector not running
    COLLECTING = 1  # Sweeping clippings into the bin
    FAULT = 2  # Collection failed; values 3-7 also map here


class DumpState(UnknownTolerantIntEnum):
    """3-bit bin-tipping state packed into DeviceData.sensor_status bits 27-29.

    The app's ``pourState``.  Source: MACarDataManager.java
    ``(sensorStatus >> 27) & 7`` + MapManualActivityNew.java
    lambda$initCarWorkState$7.
    """

    UNKNOWN = -1  # Unmodelled state code (values 4-7)
    LOWERED = 0  # Bin stowed
    RAISED = 1  # Bin lifted and ready to tip
    ADJUSTING = 2  # Collect-mode adjustment running; must be turned off first
    POURING = 3  # Clippings being tipped out
