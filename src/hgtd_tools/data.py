# This file contains all hardcoded constants
## For reporting
all_cats = [
    "Sensor",
    "Wafer",
    "ASIC",
    "Hybrid",
    "Module Flex",
    "Module",
    "Support Unit",
    "Detector Unit",
    "PEB",
    "PEB_MUX64",
    "Flex Tail",
    "HV_PS",
    "HV_module",
]
public_cats = [
    "Sensor",
    "Wafer",
    # "ASIC", add them back when significant portion is uploaded
    "Hybrid",
    "Module Flex",
    "Module",
    "Support Unit",
    "Detector Unit",
    "PEB",
    # "PEB_MUX64", add them back when significant portion is uploaded
    "Flex Tail",
    "HV_PS",
    "HV_module",
]
test_cats = [
    "HV_PS",
    "HV_module",
]
## DB internal IDs
### human-readable KoP name map to internal KoP-ID
KoPID_from_partKoPName = {
    "Sensor": 1000,
    "Wafer": 1001,
    "ASIC": 1002,
    "Hybrid": 1003,
    "Module Flex": 1004,
    "Module": 1005,
    "Detector Unit": 2407,
    "Support Unit": 2408,
    "Flex Tail": 2409,
    "PEB": 2410,
    "VTRx": 2411,
    "Slot": 2412,
    "Detector": 2414,
    "PEB_MUX64": 2415,
    "HV_PS": 2416,
    "HV_module": 2417,
}
### hardcoded part ids for testing parts (HGTD Database test)
partIDs_for_Testing = {
    "Detector Unit": 28815,
    "Detector": 6553,
    "Module": 6573,
}
### real detector parent part (its part_id)
partID_parent_Detector = 28833
### human-readable locations map to ID
relevant_location_IDs_by_shortname = {
    "ifae": 1,
    "ihep": 1401,
    "ijclab": 1122,
    "lpnhe": 1501,
    "mainz": 1481,
    "mascir": 1581,
    "ustc": 1441,
    "cern-cleanroom": 1541,  # clean room, where tests are done
    "cern": 900,  # somewhere
    "jsi": 1601,
    "test": 1521,
}
### human-readable manufacturers map to ID
relevant_manufacturer_IDs_by_shortname = {
    "ifae": 1003,
    "ihep": 1004,
    "ijclab": 1061,
    "lpnhe": 1301,
    "mainz": 1141,
    "mascir": 1241,
    "ustc": 1261,
    "test": 1161,
    "IHEP-IME": 1021,
    "USTC-IME": 1041,
    "FT_C": 1182,
    "FT_G": 1181,
    "FT_M": 1281,
    "FT_S": 1201,
}
## Serial Number decoding / encoding helpers
### defintion of chars in MO SNs: site
MO_site_id = {
    "ifae": "F",
    "ihep": "H",
    "ijclab": "J",
    "mainz": "M",
    "mascir": "A",
    "ustc": "U",
    "test": "T",
}
### defintion of chars in MO SNs: prod
MO_prod_id = {
    "prod": "M",  # main production
    "preprod": "P",  # preproduction
    "demo": "D",  # demonstrator
    "test": "T",  # test
    "other": "O",  # other
}
### known Hybrid prefixes and their human-readable names
hybrid_SN_human_map = {
    "20WHPMI": "PacTech",
    "20WHNNN": "NCAP / NCAP",
    "20WHNNI": "NCAP / IFAE",
}
### Sensor / Wafer design (manufacturer) inferred from SN characters
### Sensor SN: 20WS<M>... -> M=1,2 IHEP-IME (pre-production, production),
###                          M=3,4 USTC-IME (pre-production, production)
sensor_design_by_manu_char = {
    "1": "IHEP",
    "2": "IHEP",
    "3": "USTC",
    "4": "USTC",
}
### Wafer SN: 20WS0<M>... -> M=0 IHEP-IME, M=1 USTC-IME
wafer_design_by_manu_char = {
    "0": "IHEP",
    "1": "USTC",
}

### ASIC SN : 20WAS<V><P><E><DDD><CCC> (electronics meeting 23sept26, CDS 2910370)
### efuse codes --> SN characters
ASIC_test_site_by_code = {
    0: "J",  # IJCLab
    1: "H",  # IHEP
}

ASIC_prod_by_code = {
    0: "P",  # preprod
    1: "M",  # main prod
    2: "E",  # extra prod
    3: "R",  # replacement prod
}


### valid intervals (inclusive)
ASIC_error_range = (0, 9)
ASIC_chip_range = (1, 124)
ASIC_wafer_range = (1, 511)  # 9 bits; used when the prod has no defined range
ASIC_wafer_range_by_prod = {
    "P": (1, 224),
    "M": (1, 224),  # "M = Main production (wafer ID = 1 to 224)"
    "E": (225, 274),  # "E = Extra production (wafer ID = 225 to 274)"
    "R": (275, 349),  # "R = Replacement production (wafer ID = 275 to 349)"
}

### The design axis used for grouping (order matters: it defines report order)
SENSOR_DESIGNS = ("IHEP", "USTC")
## items for monitoring
ML_sites_to_monitor = ["ifae", "ihep", "lpnhe", "mainz", "mascir"]
MA_sites_to_monitor = ["ifae", "ihep", "ijclab", "mainz", "mascir"]
HY_sites_to_monitor = ["ifae", "ihep"]
S_W_manus_to_monitor = ["IHEP-IME", "USTC-IME"]
## Slots and their graphical representation
### define module geometry for canvas - not to scale!!!
modLongSide = 80
modShortSide = 40
### define slots - not to scale!!!
modR1M1 = {"slot": "R1M1", "x": 60, "y": 60, "w": modLongSide, "h": modShortSide}
modR2M1 = {"slot": "R2M1", "x": 160, "y": 60, "w": modLongSide, "h": modShortSide}
modR3M1 = {"slot": "R3M1", "x": 260, "y": 60, "w": modLongSide, "h": modShortSide}

modR1M2 = {"slot": "R1M2", "x": 60, "y": 120, "w": modLongSide, "h": modShortSide}
modR2M2 = {"slot": "R2M2", "x": 160, "y": 120, "w": modLongSide, "h": modShortSide}
modR3M2 = {"slot": "R3M2", "x": 260, "y": 120, "w": modLongSide, "h": modShortSide}

modR1M3 = {"slot": "R1M3", "x": 60, "y": 180, "w": modLongSide, "h": modShortSide}
modR2M3 = {"slot": "R2M3", "x": 160, "y": 180, "w": modLongSide, "h": modShortSide}
modR3M3 = {"slot": "R3M3", "x": 260, "y": 180, "w": modLongSide, "h": modShortSide}

modR1M4 = {"slot": "R1M4", "x": 60, "y": 240, "w": modLongSide, "h": modShortSide}
modR2M4 = {"slot": "R2M4", "x": 160, "y": 240, "w": modLongSide, "h": modShortSide}
modR3M4 = {"slot": "R3M4", "x": 260, "y": 240, "w": modLongSide, "h": modShortSide}

modR1M5 = {"slot": "R1M5", "x": 60, "y": 300, "w": modLongSide, "h": modShortSide}
modR2M5 = {"slot": "R2M5", "x": 160, "y": 300, "w": modLongSide, "h": modShortSide}
modR3M5 = {"slot": "R3M5", "x": 260, "y": 300, "w": modLongSide, "h": modShortSide}

modR1M6 = {"slot": "R1M6", "x": 60, "y": 360, "w": modLongSide, "h": modShortSide}
modR2M6 = {"slot": "R2M6", "x": 160, "y": 360, "w": modLongSide, "h": modShortSide}
modR3M6 = {"slot": "R3M6", "x": 260, "y": 360, "w": modLongSide, "h": modShortSide}

modR1M7 = {"slot": "R1M7", "x": 60, "y": 420, "w": modLongSide, "h": modShortSide}
modR2M7 = {"slot": "R2M7", "x": 160, "y": 420, "w": modLongSide, "h": modShortSide}
modR3M7 = {"slot": "R3M7", "x": 260, "y": 420, "w": modLongSide, "h": modShortSide}

modROTATER2M1 = {
    "slot": "R2M1",
    "x": 160,
    "y": 120,
    "w": modShortSide,
    "h": modLongSide,
}
modROTATER2M2 = {
    "slot": "R2M2",
    "x": 100,
    "y": 120,
    "w": modShortSide,
    "h": modLongSide,
}
### define DUs - not to scale!!!
allDUs = {
    "BI01": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "BI10": [modR1M1, modR1M2],
    "BI12": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "BM01": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "BM02": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
    ],
    "BM03": [modR1M1, modR1M2, modR1M3, modR2M1, modR2M2, modR2M3, modR2M4, modR2M5],
    "BM04": [modR1M1, modR1M2, modR1M3, modR1M4, modR2M1, modR2M2, modR2M3, modR2M4],
    "BM05": [modR1M1, modR1M2, modR1M3, modR2M1, modR2M2, modR2M3, modR2M4, modR2M5],
    "BM06": [modR1M1, modR1M2],
    "BM08": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
    ],
    "BM09": [modR1M1, modR1M2, modR1M3, modR2M1, modR2M2, modR2M3, modR3M1, modR3M2],
    "BM10": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "BM11": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
    ],
    "BM12": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "BO01": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
    ],
    "BO02": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "BO03": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "BO04": [
        modR1M1,
        modR1M2,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "BO05": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
    ],
    "BO06": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "BO07": [modR1M1, modR2M1, modR2M2, modR2M3],
    "BO08": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "BO10": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "BO12": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
        modR3M6,
    ],
    "FI01": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "FI10": [modR1M1, modROTATER2M1, modROTATER2M2],
    "FI12": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "FM01": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
    ],
    "FM02": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "FM03": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
    ],
    "FM04": [modR1M1, modR1M2, modR1M3, modR1M4, modR2M1, modR2M2, modR2M3, modR2M4],
    "FM05": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
    ],
    "FM06": [modR1M1, modR1M2],
    "FM08": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
        modR2M7,
    ],
    "FM09": [modR1M1, modR1M2, modR1M3, modR1M4, modR2M1, modR2M2, modR2M3, modR2M4],
    "FM10": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
    ],
    "FM11": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "FM12": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
    ],
    "FO01": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
    ],
    "FO02": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "FO03": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR2M6,
    ],
    "FO04": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
    ],
    "FO05": [
        modR1M1,
        modR1M2,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
    ],
    "FO06": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR1M6,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
    ],
    "FO07": [modR1M1, modR1M2, modR1M3, modR1M4, modR2M1],
    "FO08": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
    ],
    "FO10": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
    ],
    "FO12": [
        modR1M1,
        modR1M2,
        modR1M3,
        modR1M4,
        modR1M5,
        modR2M1,
        modR2M2,
        modR2M3,
        modR2M4,
        modR2M5,
        modR3M1,
        modR3M2,
        modR3M3,
        modR3M4,
        modR3M5,
    ],
}

# From Slot Table (per quadrant)
# Generated here: https://gitlab.cern.ch/anstein/slotsflextailspreproduction/-/blob/master/SlotTable/slotTableGenerator.ipynb?ref_type=heads
DU_Interlock_dict = {
    "BI01": ["R3M4", "R1M2"],
    "BI10": [],
    "BI12": ["R2M4", "R1M1"],
    "BM01": ["R2M3"],
    "BM02": ["R3M4"],
    "BM03": ["R1M2"],
    "BM04": ["R2M2"],
    "BM05": ["R1M2"],
    "BM06": [],
    "BM08": ["R2M2"],
    "BM09": ["R1M2"],
    "BM10": ["R2M4"],
    "BM11": ["R2M2"],
    "BM12": ["R2M3"],
    "BO01": ["R2M5"],
    "BO02": ["R2M2"],
    "BO03": ["R2M5", "R1M2"],
    "BO04": ["R2M2"],
    "BO05": ["R2M2"],
    "BO06": ["R2M3"],
    "BO07": ["R2M2"],
    "BO08": ["R2M4", "R1M1"],
    "BO10": ["R1M6"],
    "BO12": ["R3M2", "R1M4"],
    "FI01": ["R1M1", "R2M4"],
    "FI10": [],
    "FI12": ["R1M2", "R3M4"],
    "FM01": ["R2M3"],
    "FM02": ["R2M3"],
    "FM03": ["R1M4"],
    "FM04": ["R2M4"],
    "FM05": ["R2M2"],
    "FM06": [],
    "FM08": ["R1M3"],
    "FM09": ["R1M2"],
    "FM10": ["R2M3"],
    "FM11": ["R2M3"],
    "FM12": ["R3M4"],
    "FO01": ["R1M4", "R3M2"],
    "FO02": ["R1M6"],
    "FO03": ["R1M1", "R2M4"],
    "FO04": ["R2M4", "R3M1"],
    "FO05": ["R3M3"],
    "FO06": ["R2M2"],
    "FO07": [],
    "FO08": ["R1M2", "R2M5"],
    "FO10": ["R2M2"],
    "FO12": ["R2M5", "R3M2"],
}

DU_FaceColor_dict = {
    "BI01": "",
    "BI10": "",
    "BI12": "",
    "BM01": "",
    "BM02": "",
    "BM03": "",
    "BM04": "",
    "BM05": "",
    "BM06": "",
    "BM08": "",
    "BM09": "",
    "BM10": "",
    "BM11": "",
    "BM12": "",
    "BO01": "",
    "BO02": "",
    "BO03": "",
    "BO04": "",
    "BO05": "",
    "BO06": "",
    "BO07": "",
    "BO08": "",
    "BO10": "",
    "BO12": "",
    "FI01": "#9CFE9F",
    "FI10": "#FFB5B7",
    "FI12": "#FFE3CD",
    "FM01": "#FF00FF",
    "FM02": "#00AD00",
    "FM03": "#9FB8CF",
    "FM04": "#B69596",
    "FM05": "",
    "FM06": "",
    "FM08": "",
    "FM09": "#FCFC97",
    "FM10": "",
    "FM11": "",
    "FM12": "",
    "FO01": "#BA00B0",
    "FO02": "",
    "FO03": "",
    "FO04": "",
    "FO05": "",
    "FO06": "",
    "FO07": "",
    "FO08": "",
    "FO10": "",
    "FO12": "",
}

# ------------------------------------------------------------------
# Module dimensions (mm)
# ------------------------------------------------------------------
BARE_LENGTH = 39.9  # Long edge
BARE_WIDTH = 21.8  # Short edge

## Keys for DU, PEB

### DU keys
totalNModules = 0
allDUkeysStr = ""
for key in allDUs:
    allDUkeysStr += f"{key},"
    totalNModules += len(allDUs[key])
allDUkeysList = list(allDUs.keys())
### PEB keys
allPEBs = ["1F", "1B", "2F", "2B", "3F", "3B"]
F_PEBs = ["1F", "1B", "2F", "2B", "3F"]
B_PEBs = ["1F", "1B", "2F", "2B", "3B"]


## Electrical properties
module_flex_ohm_res = 11000

# ------------------------------------------------------------------
# Shipments
# ------------------------------------------------------------------
# Shipment companies as returned by the ProdDB. Fallback for when no
# /shipmentcompanies wrapper exists in util.py.
SHIPMENT_COMPANIES = {
    1: "DHL",
    2: "UPS",
    1010: "Astra",
    1011: "Self-transport (plane)",
    1012: "Self-transport (train)",
    1013: "Self-transport (car)",
}

# Statuses accepted by the ProdDB. Only "Received" has a side effect, and only
# via PUT (util.receive_shipment) — POST stores the status without moving parts.
SHIPMENT_STATUSES = ("Created", "Shipped", "Received", "Cancel")
OPEN_SHIPMENT_STATUSES = ("Created", "Shipped")
