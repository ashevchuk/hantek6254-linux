/*
 * Checks the libsigrok hantek-6xx4 command encoding against the recorded
 * Android SDK traffic. Build with run.sh; protocol.c is compiled from the
 * libsigrok tree, and the USB parts of the driver are never called.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "protocol.h"

static struct h6xx4_calibration cal;

/*
 * The acquisition code in protocol.c references these libsigrok internals,
 * which are hidden in the shared library; the test never reaches them.
 */
int sr_log(int loglevel, const char *format, ...) { (void)loglevel; (void)format; return 0; }
int std_session_send_df_frame_begin(const struct sr_dev_inst *sdi) { (void)sdi; return 0; }
int std_session_send_df_frame_end(const struct sr_dev_inst *sdi) { (void)sdi; return 0; }
int sr_session_send(const struct sr_dev_inst *sdi, const struct sr_datafeed_packet *packet)
{ (void)sdi; (void)packet; return 0; }
int sr_dev_acquisition_stop(struct sr_dev_inst *sdi) { (void)sdi; return 0; }
int std_session_send_df_end(const struct sr_dev_inst *sdi) { (void)sdi; return 0; }
int sr_session_source_remove(struct sr_session *session, int fd) { (void)session; (void)fd; return 0; }
int sr_analog_init(struct sr_datafeed_analog *analog, struct sr_analog_encoding *encoding,
		struct sr_analog_meaning *meaning, struct sr_analog_spec *spec, int digits)
{ (void)analog; (void)encoding; (void)meaning; (void)spec; (void)digits; return 0; }

static void read_u16s(char *p, uint16_t *out, int n)
{
	int i;

	for (i = 0; i < n; i++)
		out[i] = (uint16_t)strtoul(p, &p, 10);
}

static void to_hex(const uint8_t *d, int len, char *out)
{
	int i;

	for (i = 0; i < len; i++)
		sprintf(out + 2 * i, "%02x", d[i]);
}

int main(int argc, char **argv)
{
	static char line[16384];
	struct h6xx4_settings s;
	struct h6xx4_cmd cmds[H6XX4_MAX_CMDS];
	char name[128], hex[2 * H6XX4_MAX_CMD_LEN + 1];
	unsigned int v[24], roll = 0, divider = 0, bw = 0;
	struct h6xx4_roll_state roll_state;
	uint32_t roll_addr, roll_count, roll_total = 0;
	long long roll_pointer, want_addr, want_last, want_total;
	gboolean planned;
	unsigned int fpga = 0, pcb = 0, addr;
	long long pointer;
	int n = 0, idx = 0, i, vectors = 0, failures = 0, failed_vector = 0;
	FILE *f;

	f = argc > 1 ? fopen(argv[1], "r") : NULL;
	if (!f) {
		fprintf(stderr, "usage: %s cases.txt\n", argv[0]);
		return 2;
	}
	while (fgets(line, sizeof(line), f)) {
		line[strcspn(line, "\n")] = 0;
		switch (line[0]) {
		case 'O':
			read_u16s(line + 2, cal.offsets, H6XX4_CAL_OFFSET_LEN);
			break;
		case 'G':
			read_u16s(line + 2, cal.gains, H6XX4_CAL_GAIN_LEN);
			break;
		case 'R':
			sscanf(line + 2, "%u %u", &v[0], &v[1]);
			if (h6xx4_code_from_raw(v[0]) != v[1]) {
				printf("code_from_raw(%u) = %u, expected %u\n", v[0],
					h6xx4_code_from_raw(v[0]), v[1]);
				failures++;
			}
			break;
		case 'V':
			if (idx != n && !failed_vector) {
				printf("%s: %d commands built, %d expected\n", name, n, idx);
				failures++;
			}
			sscanf(line + 2, "%127s %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u",
				name, &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &v[6], &v[7], &v[8],
				&v[9], &v[10], &v[11], &v[12], &v[13], &v[14], &v[15], &v[16], &v[17],
				&v[18], &v[19], &fpga, &pcb, &roll, &divider, &bw);
			memset(&s, 0, sizeof(s));
			s.mask = v[0];
			for (i = 0; i < 4; i++) {
				s.vdiv[i] = v[1 + i];
				s.coupling[i] = v[5 + i];
				s.level[i] = v[9 + i];
			}
			s.timebase = v[13];
			s.auto_sweep = v[14];
			s.slope = v[15];
			s.trigger_source = v[16];
			s.trigger_level = v[17];
			s.trigger_position = v[18];
			s.depth = v[19];
			s.roll = roll;
			s.divider = divider;
			for (i = 0; i < 4; i++)
				s.bandwidth_limit[i] = (bw >> i) & 1;
			memset(&roll_state, 0, sizeof(roll_state));
			roll_total = 0;
			n = h6xx4_build_configure(&s, &cal, fpga, pcb, cmds);
			idx = 0;
			failed_vector = 0;
			vectors++;
			break;
		case 'C':
			if (failed_vector)
				break;
			if (idx >= n) {
				printf("%s: command %d missing, expected %s\n", name, idx, line + 2);
				failures++;
				failed_vector = 1;
				break;
			}
			to_hex(cmds[idx].data, cmds[idx].len, hex);
			if (strcmp(hex, line + 2)) {
				printf("%s: command %d is %s, expected %s\n", name, idx, hex, line + 2);
				failures++;
				failed_vector = 1;
			}
			idx++;
			break;
		case 'S':
			sscanf(line + 2, "%lld %lld %lld %lld", &roll_pointer, &want_addr,
				&want_last, &want_total);
			planned = h6xx4_roll_step(&roll_state, roll_pointer, s.mask,
				&roll_addr, &roll_count);
			if (planned)
				roll_total += roll_count;
			if ((planned ? (long long)roll_addr : -1) != want_addr
					|| roll_state.last != want_last || roll_total != want_total) {
				printf("%s: roll read at pointer %lld gives address %lld, last %u, total %u;"
					" expected %lld, %lld, %lld\n", name, roll_pointer,
					planned ? (long long)roll_addr : -1, roll_state.last, roll_total,
					want_addr, want_last, want_total);
				failures++;
			}
			break;
		case 'P':
			sscanf(line + 2, "%lld %u", &pointer, &addr);
			if (h6xx4_start_address(&s, pointer, fpga) != addr) {
				printf("%s: start address %u, expected %u\n", name,
					h6xx4_start_address(&s, pointer, fpga), addr);
				failures++;
			}
			break;
		}
	}
	if (idx != n && !failed_vector) {
		printf("%s: %d commands built, %d expected\n", name, n, idx);
		failures++;
	}
	fclose(f);
	printf("%d vectors, %d failures\n", vectors, failures);

	return failures ? 1 : 0;
}
