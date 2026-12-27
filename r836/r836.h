/*
 * Rafael Micro R836 silicon tuner driver
 */

#ifndef R836_H
#define R836_H

#include <linux/types.h>
#include <linux/i2c.h>
#include <media/dvb_frontend.h>

struct r836_config {
	/* tuner 7-bit i2c address */
	u8 i2c_address;
	u32 xtal;
};

struct dvb_frontend *r836_attach(struct dvb_frontend *fe,
		struct r836_config *cfg, struct i2c_adapter *i2c);

#endif /* R836_H */
