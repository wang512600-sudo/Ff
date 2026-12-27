#!/usr/bin/env python3
"""Patch the cloned gtx-dvb-frontends tree to add the R836 tuner driver.

Usage: patch_fe.py <fe_dir> <mode>
  mode = tc    -> avl6862_ops.delsys = {DVB-T, DVB-T2, DVB-C}  (R836 only build)
  mode = sat   -> avl6862_ops.delsys = {DVB-S, DVB-S2}          (AV2018 only build)
  mode = dual  -> avl6862_ops.delsys = {DVB-T, DVB-T2, DVB-C, DVB-S, DVB-S2}
"""
import sys, os

fe = sys.argv[1]
mode = sys.argv[2] if len(sys.argv) > 2 else "tc"

# ------------------------------------------------------------------ Kbuild
p = os.path.join(fe, "Kbuild")
s = open(p).read()
if "r836.o" not in s:
    old = "\tmxl248.o\n"
    assert old in s, "Kbuild: mxl248.o tail not found"
    s = s.replace(old, "\tmxl248.o r836.o r836_core.o\n", 1)
    open(p, "w").write(s)
print("Kbuild ok")

# ------------------------------------------------------------- wrappers
p = os.path.join(fe, "aml_dvb_extern_wrappers.c")
s = open(p).read()

if '#include "r836.h"' not in s:
    old = '#include "r912.h"\n'
    assert old in s, "wrappers: r912.h include not found"
    s = s.replace(old, '#include "r912.h"\n#include "r836.h"\n', 1)

if "aml_r836_attach" not in s:
    marker = "struct dvb_frontend *aml_m88dm6k_attach(const struct demod_config *cfg)"
    assert marker in s, "wrappers: m88dm6k marker not found"
    fn = """struct dvb_frontend *aml_r836_attach(struct dvb_frontend *fe,
				       const struct tuner_config *cfg)
{
	struct r836_config r836cfg = {
		.i2c_address = cfg->i2c_addr,
		.xtal = cfg->xtal == 0 ? 16000000 : 24000000, /* 0: 16MHz, 1: 24MHz */
	};

	return r836_attach(fe, &r836cfg, cfg->i2c_adap);
}

"""
    s = s.replace(marker, fn + marker, 1)

if "AM_TUNER_R836" not in s:
    old = "\ttuner_attach_register_cb(AM_TUNER_R912, aml_r912_attach);\n"
    assert old in s, "wrappers: r912 register not found"
    s = s.replace(old, old + "\ttuner_attach_register_cb(AM_TUNER_R836, aml_r836_attach);\n", 1)

if mode == "dual":
    # tuner0 = R836 (T/C), tuner1 = AV2018 (S/S2), both on the same AVL6862
    # frontend -> capture tuner0 ops/priv, attach tuner1, install the
    # delivery-system dispatching tuner layer from r836.c.
    old = "\tstruct dvb_frontend *fe;\n\n\taml_dvb_extern_reset(&cfg->reset);\n\tfe = avl6862_attach(&avl68xxcfg, cfg->i2c_adap);"
    assert old in s, "wrappers: avl6x62 decl not found"
    new = ("\tstruct dvb_frontend *fe;\n"
           "\tstruct dvb_tuner_ops tuner0_ops;\n"
           "\tvoid *tuner0_priv = NULL;\n\n"
           "\taml_dvb_extern_reset(&cfg->reset);\n"
           "\tfe = avl6862_attach(&avl68xxcfg, cfg->i2c_adap);")
    s = s.replace(old, new, 1)

    old = ("\t\tif (tuner->attach(tuner, fe, &cfg->tuner0) == NULL) {\n"
           "\t\t\tpr_err(\"AVL68xx: failed to attach tuner0 %s\\n\", tuner->name);\n"
           "\t\t}\n"
           "\t}\n")
    assert old in s, "wrappers: tuner0 block not found"
    new = ("\t\tif (tuner->attach(tuner, fe, &cfg->tuner0) == NULL) {\n"
           "\t\t\tpr_err(\"AVL68xx: failed to attach tuner0 %s\\n\", tuner->name);\n"
           "\t\t}\n"
           "\t\tmemcpy(&tuner0_ops, &fe->ops.tuner_ops, sizeof(tuner0_ops));\n"
           "\t\ttuner0_priv = fe->tuner_priv;\n"
           "\t}\n")
    s = s.replace(old, new, 1)

    old = ("\tif (cfg->tuner1.id != AM_TUNER_NONE) {\n"
           "\t\tpr_err(\"AVL68xx: failed to attach tuner1, dual tuner not supported\\n\");\n"
           "\t}\n")
    assert old in s, "wrappers: tuner1 block not found"
    new = ("\tif (cfg->tuner1.id != AM_TUNER_NONE) {\n"
           "\t\tconst struct tuner_module *tuner1 = aml_get_tuner_module(cfg->tuner1.id);\n"
           "\t\tif (!tuner1 || tuner1->attach(tuner1, fe, &cfg->tuner1) == NULL) {\n"
           "\t\t\tpr_err(\"AVL68xx: failed to attach tuner1 %s\\n\",\n"
           "\t\t\t       tuner1 ? tuner1->name : \"none\");\n"
           "\t\t} else if (tuner0_priv) {\n"
           "\t\t\taml_dual_tuner_install(fe, &tuner0_ops, tuner0_priv);\n"
           "\t\t} else {\n"
           "\t\t\tpr_err(\"AVL68xx: tuner0 not attached, tuner1 left as primary\\n\");\n"
           "\t\t}\n"
           "\t}\n")
    s = s.replace(old, new, 1)

open(p, "w").write(s)
print("wrappers ok")

# ------------------------------------------------------------- avl6862.c
p = os.path.join(fe, "avl6862.c")
s = open(p).read()
old = ".delsys = {SYS_DVBT, SYS_DVBT2, SYS_DVBC_ANNEX_A, SYS_DVBC_ANNEX_B, SYS_DVBS, SYS_DVBS2},"
assert old in s, "avl6862: delsys line not found"
if mode == "tc":
    new = ".delsys = {SYS_DVBT, SYS_DVBT2, SYS_DVBC_ANNEX_A},"
elif mode == "sat":
    new = ".delsys = {SYS_DVBS, SYS_DVBS2},"
elif mode == "dual":
    new = ".delsys = {SYS_DVBT, SYS_DVBT2, SYS_DVBC_ANNEX_A, SYS_DVBS, SYS_DVBS2},"
else:
    raise SystemExit("bad mode %s" % mode)
s = s.replace(old, new, 1)

if mode == "sat":
    old2 = "\t\t\tFE_CAN_MULTISTREAM             |\n"
    assert old2 in s, "avl6862: FE_CAN_MULTISTREAM line not found"
    s = s.replace(old2, "", 1)

open(p, "w").write(s)
print("avl6862 ok: mode=%s -> %s" % (mode, new))
