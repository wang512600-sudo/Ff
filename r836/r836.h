#ifndef R836_H
#define R836_H
#include <linux/types.h>
#include <linux/i2c.h>
#include <media/dvb_frontend.h>

struct r836_config {
	u8 i2c_address;
	u32 xtal;
};

struct dvb_frontend *r836_attach(struct dvb_frontend *fe,
		struct r836_config *cfg, struct i2c_adapter *i2c);

/* Wrap two already-attached tuners (ops0/priv0 = tuner0, current
 * fe->ops.tuner_ops/fe->tuner_priv = tuner1) into a delivery-system
 * dispatching tuner layer (DVB-S/S2 -> tuner1, others -> tuner0). */
void aml_dual_tuner_install(struct dvb_frontend *fe,
		const struct dvb_tuner_ops *ops0, void *priv0);

#endif
