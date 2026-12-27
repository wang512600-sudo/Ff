// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Rafael Micro R836 silicon tuner driver (GT Combo: R836 @ 0x3a)
 *
 * The R836 shares the AVL6862 DVB I2C bus and is only reachable while the
 * AVL6862 I2C repeater (gate, 0x11801c = 0x07) is open.  The demod driver
 * opens/closes that gate around fe->ops.tuner_ops.set_params().
 *
 * Register access (verified on GT Combo hardware):
 *   write: [reg, val] or burst [reg, val0..valN] in one transfer
 *          (long writes are split in 13 data byte chunks)
 *   read : raw block read starting at register 0, every byte is bit-reversed
 *
 * The vendor register/calibration library (Rafael Micro R836_v2.9J4) lives in
 * r836_core.c and uses the I2C primitives implemented below.
 */
#include <linux/delay.h>
#include <linux/bitrev.h>
#include <linux/i2c.h>
#include <linux/slab.h>
#include <linux/string.h>
#include <linux/module.h>
#include <media/dvb_frontend.h>

#include "r836.h"
#include "r836_core.h"

#define R836_BURST_SZ 13

struct r836_priv {
	struct r836_config cfg;
	struct i2c_adapter *i2c;
	u8 inited;
};

static struct i2c_adapter *r836_i2c_adap;
static u8 r836_i2c_addr = 0x3a;

static int r836_xfer(const u8 *wbuf, int wlen, u8 *rbuf, int rlen)
{
	struct i2c_msg msgs[2];
	int n = 0, ret;

	if (!r836_i2c_adap)
		return -ENODEV;

	if (wlen > 0) {
		msgs[n].addr = r836_i2c_addr;
		msgs[n].flags = 0;
		msgs[n].len = wlen;
		msgs[n].buf = (u8 *)wbuf;
		n++;
	}
	if (rlen > 0) {
		msgs[n].addr = r836_i2c_addr;
		msgs[n].flags = I2C_M_RD;
		msgs[n].len = rlen;
		msgs[n].buf = rbuf;
		n++;
	}

	ret = i2c_transfer(r836_i2c_adap, msgs, n);
	if (ret == n)
		return 0;
	if (ret < 0)
		return ret;
	return -EIO;
}

/* vendor I2C_Write(): one register */
R840_ErrCode r836_i2c_write(I2C_TYPE *info)
{
	u8 buf[2];

	buf[0] = info->RegAddr;
	buf[1] = info->Data;

	return r836_xfer(buf, 2, NULL, 0) ? RT_Fail : RT_Success;
}

/* vendor I2C_Write_Len(): register burst write */
R840_ErrCode r836_i2c_write_len(I2C_LEN_TYPE *info)
{
	u8 buf[R836_BURST_SZ + 1];
	int off = 0, len = info->Len;

	if (len <= 0 || len > (int)sizeof(info->Data))
		return RT_Fail;

	while (len > 0) {
		int n = len > R836_BURST_SZ ? R836_BURST_SZ : len;

		buf[0] = info->RegAddr + off;
		memcpy(&buf[1], &info->Data[off], n);
		if (r836_xfer(buf, n + 1, NULL, 0))
			return RT_Fail;
		off += n;
		len -= n;
	}
	return RT_Success;
}

/* vendor I2C_Read_Len(): block read from register 0, bit-reversed */
R840_ErrCode r836_i2c_read_len(I2C_LEN_TYPE *info)
{
	u8 buf[64];
	int i, len = info->Len;

	if (len <= 0 || len > (int)sizeof(buf) || len > (int)sizeof(info->Data))
		return RT_Fail;

	if (r836_xfer(NULL, 0, buf, len))
		return RT_Fail;

	for (i = 0; i < len; i++)
		info->Data[i] = bitrev8(buf[i]);

	return RT_Success;
}

void r836_delay_ms(int ms)
{
	if (ms < 1)
		ms = 1;
	msleep(ms);
}

static int r836_init_hw(struct r836_priv *priv)
{
	R840_ErrCode ret;

	ret = R840_Init();
	if (ret != RT_Success) {
		dev_err(&priv->i2c->dev, "r836: R840_Init failed\n");
		return -EIO;
	}
	priv->inited = 1;
	dev_info(&priv->i2c->dev, "r836: initialized (%s)\n", VERSION);
	return 0;
}

static int r836_init(struct dvb_frontend *fe)
{
	struct r836_priv *priv = fe->tuner_priv;

	if (!priv)
		return -EINVAL;

	return r836_init_hw(priv);
}

static int r836_set_params(struct dvb_frontend *fe)
{
	struct dtv_frontend_properties *c = &fe->dtv_property_cache;
	struct r836_priv *priv = fe->tuner_priv;
	R840_Set_Info info;
	R840_ErrCode ret;

	if (!priv)
		return -EINVAL;

	memset(&info, 0, sizeof(info));
	info.RF_KHz = c->frequency / 1000;
	info.R840_LT = LT_OFF;
	info.R840_ClkOutMode = CLK_OUT_OFF;
	info.R840_IfAgc_Select = IF_AGC1;

	/* AVL6862 expects a 5 MHz IF: use the *_IF_5M standard table */
	switch (c->delivery_system) {
	case SYS_DVBC_ANNEX_A:
	case SYS_DVBC_ANNEX_C:
		if (c->bandwidth_hz && c->bandwidth_hz <= 6000000)
			info.R840_Standard = R840_DVB_C_6M_IF_5M;
		else
			info.R840_Standard = R840_DVB_C_8M_IF_5M;
		break;
	case SYS_DVBT:
	case SYS_DVBT2:
	default:
		if (c->bandwidth_hz && c->bandwidth_hz <= 1700000)
			info.R840_Standard = R840_DVB_T2_1_7M_IF_5M;
		else if (c->bandwidth_hz && c->bandwidth_hz <= 6000000)
			info.R840_Standard = R840_DVB_T2_6M_IF_5M;
		else if (c->bandwidth_hz && c->bandwidth_hz <= 7000000)
			info.R840_Standard = R840_DVB_T2_7M_IF_5M;
		else
			info.R840_Standard = R840_DVB_T2_8M_IF_5M;
		break;
	}

	if (!R840_Initial_done_flag) {
		ret = R840_Init();
		if (ret != RT_Success) {
			dev_err(&priv->i2c->dev, "r836: init failed\n");
			return -EIO;
		}
		priv->inited = 1;
	}

	ret = R840_SetPllData(info);
	dev_info(&priv->i2c->dev,
		 "r836: ds=%d freq=%u kHz bw=%u std=%d -> %s\n",
		 c->delivery_system, info.RF_KHz, c->bandwidth_hz,
		 info.R840_Standard, ret == RT_Success ? "ok" : "FAIL");

	return ret == RT_Success ? 0 : -EIO;
}

static void r836_release(struct dvb_frontend *fe)
{
	struct r836_priv *priv = fe->tuner_priv;

	fe->tuner_priv = NULL;
	kfree(priv);
}

static const struct dvb_tuner_ops r836_tuner_ops = {
	.info = {
		.name = "Rafael R836",
	},
	.release = r836_release,
	.init = r836_init,
	.set_params = r836_set_params,
};

struct dvb_frontend *r836_attach(struct dvb_frontend *fe,
				 struct r836_config *cfg, struct i2c_adapter *i2c)
{
	struct r836_priv *priv;

	if (!fe || !cfg || !i2c)
		return NULL;

	priv = kzalloc(sizeof(*priv), GFP_KERNEL);
	if (!priv)
		return NULL;

	priv->cfg = *cfg;
	priv->i2c = i2c;

	r836_i2c_adap = i2c;
	r836_i2c_addr = cfg->i2c_address;

	dev_info(&i2c->dev, "r836: attached at 0x%02x (xtal %u Hz)\n",
		 cfg->i2c_address, cfg->xtal);

	/* Warm up the tuner while we still can drive the demod I2C gate.
	 * Attached through a demod, fe->ops.i2c_gate_ctrl is already valid.
	 * Otherwise init is retried lazily from set_params().
	 */
	if (fe->ops.i2c_gate_ctrl) {
		fe->ops.i2c_gate_ctrl(fe, 1);
		r836_init_hw(priv);
		fe->ops.i2c_gate_ctrl(fe, 0);
	}

	memcpy(&fe->ops.tuner_ops, &r836_tuner_ops,
	       sizeof(struct dvb_tuner_ops));
	fe->tuner_priv = priv;

	return fe;
}

/* ------------------------------------------------------------------
 * Dual tuner support: R836 (DVB-T/T2/C) + AV2018 (DVB-S/S2) share the
 * same AVL6862 frontend.  fe->ops.tuner_ops can only hold one tuner,
 * so this layer keeps both tuner op sets and dispatches by delivery
 * system: DVB-S/S2 -> tuner1 (AV2018), everything else -> tuner0 (R836).
 * ------------------------------------------------------------------ */
struct aml_dual_tuner {
	struct dvb_tuner_ops ops[2];
	void *priv[2];
	struct dvb_frontend *fe;
};

static int aml_dual_idx(struct dvb_frontend *fe)
{
	switch (fe->dtv_property_cache.delivery_system) {
	case SYS_DVBS:
	case SYS_DVBS2:
		return 1;
	default:
		return 0;
	}
}

static int aml_dual_init(struct dvb_frontend *fe)
{
	struct aml_dual_tuner *dp = fe->tuner_priv;
	void *saved = fe->tuner_priv;
	int i, ret = 0, r;

	for (i = 0; i < 2; i++) {
		if (!dp->ops[i].init)
			continue;
		fe->tuner_priv = dp->priv[i];
		r = dp->ops[i].init(fe);
		if (r && !ret)
			ret = r;
	}
	fe->tuner_priv = saved;
	return ret;
}

static int aml_dual_sleep(struct dvb_frontend *fe)
{
	struct aml_dual_tuner *dp = fe->tuner_priv;
	void *saved = fe->tuner_priv;
	int i;

	for (i = 0; i < 2; i++) {
		if (!dp->ops[i].sleep)
			continue;
		fe->tuner_priv = dp->priv[i];
		dp->ops[i].sleep(fe);
	}
	fe->tuner_priv = saved;
	return 0;
}

static int aml_dual_set_params(struct dvb_frontend *fe)
{
	struct aml_dual_tuner *dp = fe->tuner_priv;
	void *saved = fe->tuner_priv;
	int idx = aml_dual_idx(fe);
	int ret;

	if (!dp->ops[idx].set_params) {
		ret = -ENODEV;
	} else {
		fe->tuner_priv = dp->priv[idx];
		ret = dp->ops[idx].set_params(fe);
	}
	fe->tuner_priv = saved;
	pr_info("r836: dual set_params ds=%d -> tuner%d (%s) ret=%d\n",
		fe->dtv_property_cache.delivery_system, idx,
		dp->ops[idx].info.name, ret);
	return ret;
}

static int aml_dual_get_rf_strength(struct dvb_frontend *fe, u16 *strength)
{
	struct aml_dual_tuner *dp = fe->tuner_priv;
	void *saved = fe->tuner_priv;
	int idx = aml_dual_idx(fe);
	int ret = -ENODEV;

	if (dp->ops[idx].get_rf_strength) {
		fe->tuner_priv = dp->priv[idx];
		ret = dp->ops[idx].get_rf_strength(fe, strength);
	}
	fe->tuner_priv = saved;
	return ret;
}

static void aml_dual_release(struct dvb_frontend *fe)
{
	struct aml_dual_tuner *dp = fe->tuner_priv;
	void *saved = fe->tuner_priv;
	int i;

	for (i = 0; i < 2; i++) {
		if (!dp->ops[i].release)
			continue;
		fe->tuner_priv = dp->priv[i];
		dp->ops[i].release(fe);
	}
	fe->tuner_priv = saved;
	kfree(dp);
}

static const struct dvb_tuner_ops aml_dual_tuner_ops = {
	.info = {
		.name = "Dual tuner (R836 + AV2018)",
	},
	.release = aml_dual_release,
	.init = aml_dual_init,
	.sleep = aml_dual_sleep,
	.set_params = aml_dual_set_params,
	.get_rf_strength = aml_dual_get_rf_strength,
};

void aml_dual_tuner_install(struct dvb_frontend *fe,
			    const struct dvb_tuner_ops *ops0, void *priv0)
{
	struct aml_dual_tuner *dp;

	if (!fe || !ops0 || !priv0)
		return;

	dp = kzalloc(sizeof(*dp), GFP_KERNEL);
	if (!dp)
		return;

	dp->fe = fe;
	dp->ops[0] = *ops0;
	dp->priv[0] = priv0;
	dp->ops[1] = fe->ops.tuner_ops;
	dp->priv[1] = fe->tuner_priv;

	memcpy(&fe->ops.tuner_ops, &aml_dual_tuner_ops,
	       sizeof(aml_dual_tuner_ops));
	fe->tuner_priv = dp;

	pr_info("r836: dual tuner installed: tuner0=%s tuner1=%s\n",
		dp->ops[0].info.name, dp->ops[1].info.name);
}

MODULE_DESCRIPTION("Rafael R836 silicon tuner driver");
MODULE_LICENSE("GPL");
