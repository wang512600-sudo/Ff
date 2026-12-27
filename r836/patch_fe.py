#!/usr/bin/env python3
"""Patch the cloned gtx-dvb-frontends tree to add the R836 tuner driver.

Usage: patch_fe.py <fe_dir> <mode>
  mode = tc    -> avl6862_ops.delsys = {DVB-T, DVB-T2, DVB-C}  (R836 only build)
  mode = sat   -> avl6862_ops.delsys = {DVB-S, DVB-S2}          (AV2018 only build)
  mode = dual  -> avl6862_ops.delsys = {DVB-T, DVB-T2, DVB-C, DVB-S, DVB-S2}
                  + delivery-system dispatching tuner mux (R836 + AV2018 on 1 frontend)
  mode = ab    -> two logical frontends (fe0 = T/C via R836, fe1 = S/S2 via AV2018)
                  on the same physical AVL6862, serialized by a shared mutex;
                  E2 shows tuner A (C/T2) and tuner B (S/S2)
"""
import sys, os

fe = sys.argv[1]
mode = sys.argv[2] if len(sys.argv) > 2 else "tc"
assert mode in ("tc", "sat", "dual", "ab"), "bad mode %s" % mode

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

elif mode == "ab":
    old = ("\tstruct avl6862_config avl68xxcfg = {\n"
           "\t\t.demod_address = cfg->i2c_addr,\n"
           "\t\t.dual_tuner = dual_tuner,")
    assert old in s, "wrappers: avl68xxcfg init not found"
    new = ("\tstruct avl6862_config avl68xxcfg = {\n"
           "\t\t.demod_address = cfg->i2c_addr,\n"
           "\t\t.dual_tuner = dual_tuner,\n"
           "\t\t.role = (cfg->tuner0.id == AM_TUNER_R836) ? AVL6862_ROLE_TC :\n"
           "\t\t\t(cfg->tuner0.id == AM_TUNER_AV2018) ? AVL6862_ROLE_SAT : AVL6862_ROLE_FULL,")
    s = s.replace(old, new, 1)

open(p, "w").write(s)
print("wrappers ok (mode=%s)" % mode)

# ------------------------------------------------------------- avl6862.h
if mode == "ab":
    p = os.path.join(fe, "avl6862.h")
    s = open(p).read()
    old = "\tint\t\tgpio_lock_led;\n};"
    assert old in s, "avl6862.h: config tail not found"
    new = ("\tint\t\tgpio_lock_led;\n"
           "\tint\t\trole; /* AVL6862_ROLE_* */\n"
           "};\n\n"
           "#define AVL6862_ROLE_FULL 0\n"
           "#define AVL6862_ROLE_TC   1\n"
           "#define AVL6862_ROLE_SAT  2")
    s = s.replace(old, new, 1)
    open(p, "w").write(s)
    print("avl6862.h ok")

# ------------------------------------------------------------- avl6862.c
p = os.path.join(fe, "avl6862.c")
s = open(p).read()

if mode in ("tc", "sat", "dual"):
    old = ".delsys = {SYS_DVBT, SYS_DVBT2, SYS_DVBC_ANNEX_A, SYS_DVBC_ANNEX_B, SYS_DVBS, SYS_DVBS2},"
    assert old in s, "avl6862: delsys line not found"
    new = {
        "tc": ".delsys = {SYS_DVBT, SYS_DVBT2, SYS_DVBC_ANNEX_A},",
        "sat": ".delsys = {SYS_DVBS, SYS_DVBS2},",
        "dual": ".delsys = {SYS_DVBT, SYS_DVBT2, SYS_DVBC_ANNEX_A, SYS_DVBS, SYS_DVBS2},",
    }[mode]
    s = s.replace(old, new, 1)
    if mode == "sat":
        old2 = "\t\t\tFE_CAN_MULTISTREAM             |\n"
        assert old2 in s, "avl6862: FE_CAN_MULTISTREAM line not found"
        s = s.replace(old2, "", 1)

if mode == "ab":
    # 1) shared mutex
    old = '#include "avl6862_priv.h"\n'
    assert old in s, "avl6862.c: include not found"
    s = s.replace(old, old + (
        "#include <linux/mutex.h>\n"
        "/* Two logical frontends (T/C and S/S2) share one physical AVL6862\n"
        " * demodulator and one TS output; serialize all hardware operations. */\n"
        "static DEFINE_MUTEX(avl6862_hw_mutex);\n"), 1)

    # 2) rename hardware implementations, add locking wrappers later
    for fn in ("diseqc", "burst", "set_tone", "set_voltage", "read_status",
               "set_frontend", "init", "sleep"):
        pat = "static int avl6862_%s(" % fn
        assert pat in s, "avl6862.c: %s not found" % fn
        s = s.replace(pat, "static int __avl6862_%s(" % fn, 1)

    # 3) role-aware init
    old = ("static int __avl6862_init(struct dvb_frontend *fe)\n"
           "{\n"
           "\tstruct avl6862_priv *priv = fe->demodulator_priv;\n"
           "\tif (priv->config->dual_tuner) {\n"
           "\t\treturn avl6862_set_dvbmode(fe, SYS_DVBS);\n"
           "\t} \n"
           "\telse {\n"
           "\t\treturn avl6862_set_dvbmode(fe, SYS_DVBT);\n"
           "\t} \n"
           "}")
    assert old in s, "avl6862.c: init body not found"
    new = ("static int __avl6862_init(struct dvb_frontend *fe)\n"
           "{\n"
           "\tstruct avl6862_priv *priv = fe->demodulator_priv;\n"
           "\tif (priv->config->role == AVL6862_ROLE_SAT)\n"
           "\t\treturn avl6862_set_dvbmode(fe, SYS_DVBS);\n"
           "\tif (priv->config->role == AVL6862_ROLE_TC)\n"
           "\t\treturn avl6862_set_dvbmode(fe, SYS_DVBT);\n"
           "\tif (priv->config->dual_tuner)\n"
           "\t\treturn avl6862_set_dvbmode(fe, SYS_DVBS);\n"
           "\treturn avl6862_set_dvbmode(fe, SYS_DVBT);\n"
           "}")
    s = s.replace(old, new, 1)

    # 4) lock the whole tune sequence (set_frontend + read_status)
    old = ("static int avl6862_tune(struct dvb_frontend *fe, bool re_tune,\n"
           "\tunsigned int mode_flags, unsigned int *delay, enum fe_status *status)\n"
           "{\n"
           "\t*delay = HZ / 5;\n"
           "\tif (re_tune) {\n"
           "\t\tint ret = avl6862_set_frontend(fe);\n"
           "\t\tif (ret)\n"
           "\t\t\treturn ret;\n"
           "\t}\n"
           "\treturn avl6862_read_status(fe, status);\n"
           "}")
    assert old in s, "avl6862.c: tune body not found"
    new = ("static int avl6862_tune(struct dvb_frontend *fe, bool re_tune,\n"
           "\tunsigned int mode_flags, unsigned int *delay, enum fe_status *status)\n"
           "{\n"
           "\tint ret = 0;\n\n"
           "\tmutex_lock(&avl6862_hw_mutex);\n"
           "\t*delay = HZ / 5;\n"
           "\tif (re_tune) {\n"
           "\t\tret = __avl6862_set_frontend(fe);\n"
           "\t\tif (ret)\n"
           "\t\t\tgoto out;\n"
           "\t}\n"
           "\tret = __avl6862_read_status(fe, status);\n"
           "out:\n"
           "\tmutex_unlock(&avl6862_hw_mutex);\n"
           "\treturn ret;\n"
           "}")
    s = s.replace(old, new, 1)

    # 5) locking wrappers (same names as the original ops)
    marker = "static struct dvb_frontend_ops avl6862_ops = {"
    assert marker in s, "avl6862.c: ops marker not found"
    wrappers = """static int avl6862_init(struct dvb_frontend *fe)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_init(fe);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

static int avl6862_sleep(struct dvb_frontend *fe)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_sleep(fe);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

static int avl6862_diseqc(struct dvb_frontend *fe,
	struct dvb_diseqc_master_cmd *cmd)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_diseqc(fe, cmd);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

static int avl6862_burst(struct dvb_frontend *fe, enum fe_sec_mini_cmd burst)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_burst(fe, burst);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

static int avl6862_set_tone(struct dvb_frontend* fe, enum fe_sec_tone_mode tone)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_set_tone(fe, tone);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

static int avl6862_set_voltage(struct dvb_frontend* fe, enum fe_sec_voltage voltage)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_set_voltage(fe, voltage);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

static int avl6862_read_status(struct dvb_frontend *fe, enum fe_status *status)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_read_status(fe, status);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

static int avl6862_set_frontend(struct dvb_frontend *fe)
{
	int ret;
	mutex_lock(&avl6862_hw_mutex);
	ret = __avl6862_set_frontend(fe);
	mutex_unlock(&avl6862_hw_mutex);
	return ret;
}

"""
    s = s.replace(marker, wrappers + marker, 1)

    # 6) role-specific delsys + name in attach
    old = ("\tif (config->dual_tuner)\n"
           "\t\tmemcpy(&priv->frontend.ops, &avl6862_ops, sizeof(struct dvb_frontend_ops));\n"
           "\telse\n"
           "\t\tmemcpy(&priv->frontend.ops, &avl6762_ops, sizeof(struct dvb_frontend_ops));\n")
    assert old in s, "avl6862.c: attach ops memcpy not found"
    new = old + (
        "\n"
        "\t/* A/B split: two logical frontends share one AVL6862 demod, each\n"
        "\t * advertising only the delivery systems of its own RF input. */\n"
        "\tif (config->role != AVL6862_ROLE_FULL) {\n"
        "\t\tmemset(priv->frontend.ops.delsys, 0,\n"
        "\t\t       sizeof(priv->frontend.ops.delsys));\n"
        "\t\tif (config->role == AVL6862_ROLE_TC) {\n"
        "\t\t\tpriv->frontend.ops.delsys[0] = SYS_DVBT;\n"
        "\t\t\tpriv->frontend.ops.delsys[1] = SYS_DVBT2;\n"
        "\t\t\tpriv->frontend.ops.delsys[2] = SYS_DVBC_ANNEX_A;\n"
        "\t\t\tstrscpy(priv->frontend.ops.info.name,\n"
        "\t\t\t\t\"Availink avl6862 (T/C)\",\n"
        "\t\t\t\tsizeof(priv->frontend.ops.info.name));\n"
        "\t\t} else if (config->role == AVL6862_ROLE_SAT) {\n"
        "\t\t\tpriv->frontend.ops.delsys[0] = SYS_DVBS;\n"
        "\t\t\tpriv->frontend.ops.delsys[1] = SYS_DVBS2;\n"
        "\t\t\tstrscpy(priv->frontend.ops.info.name,\n"
        "\t\t\t\t\"Availink avl6862 (S/S2)\",\n"
        "\t\t\t\tsizeof(priv->frontend.ops.info.name));\n"
        "\t\t}\n"
        "\t}\n")
    s = s.replace(old, new, 1)

open(p, "w").write(s)
print("avl6862 ok: mode=%s" % mode)
