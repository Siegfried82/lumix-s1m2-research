/* Tests the real client source with a fully local transport. Never links to
 * libusb. Any attempted enumeration/open aborts; init is counted for CLI checks. */
#define main svc_probe_main
#include "../svc_probe.c"
#undef main
#include <assert.h>

enum reply_mode {
    FULL, SHORT_16, SHORT_262, WRONG_CLASS, WRONG_HEADER, WRONG_OPCODE,
    BAD_CHECKSUM, SHORT_TRANSFER
};
static enum reply_mode mock_mode;
static unsigned mock_out_count, mock_control_count, mock_init_count;
static uint32_t mock_addresses[8], mock_ends[8];

int libusb_init(libusb_context **c) { (void)c; mock_init_count++; return -1; }
void libusb_exit(libusb_context *c) { (void)c; abort(); }
ssize_t libusb_get_device_list(libusb_context *c, libusb_device ***l) { (void)c; (void)l; abort(); }
void libusb_free_device_list(libusb_device **l, int u) { (void)l; (void)u; abort(); }
int libusb_get_device_descriptor(libusb_device *d, struct libusb_device_descriptor *v) { (void)d; (void)v; abort(); }
int libusb_get_active_config_descriptor(libusb_device *d, struct libusb_config_descriptor **v) { (void)d; (void)v; abort(); }
void libusb_free_config_descriptor(struct libusb_config_descriptor *v) { (void)v; abort(); }
uint8_t libusb_get_bus_number(libusb_device *d) { (void)d; abort(); }
uint8_t libusb_get_device_address(libusb_device *d) { (void)d; abort(); }
int libusb_open(libusb_device *d, libusb_device_handle **h) { (void)d; (void)h; abort(); }
void libusb_close(libusb_device_handle *h) { (void)h; abort(); }
int libusb_claim_interface(libusb_device_handle *h, int n) { (void)h; (void)n; abort(); }
int libusb_release_interface(libusb_device_handle *h, int n) { (void)h; (void)n; abort(); }
int libusb_set_auto_detach_kernel_driver(libusb_device_handle *h, int e) { (void)h; (void)e; abort(); }
const char *libusb_error_name(int e) { (void)e; return "OFFLINE_MOCK_ERROR"; }
int libusb_control_transfer(libusb_device_handle *h, uint8_t rt, uint8_t r,
                           uint16_t v, uint16_t i, unsigned char *d,
                           uint16_t l, unsigned int t) {
    (void)h; (void)rt; (void)r; (void)v; (void)i; (void)d; (void)l; (void)t;
    mock_control_count++;
    return 0;
}

static uint32_t u32le(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint8_t payload_byte(uint32_t address, unsigned offset) {
    return (uint8_t)(address / BLOCK_DATA_LEN + offset);
}

int libusb_bulk_transfer(libusb_device_handle *h, unsigned char ep,
                        unsigned char *d, int len, int *n, unsigned int t) {
    (void)h; (void)t;
    if (!(ep & 0x80)) {
        assert(len == BLOCK_FRAME_LEN && d[0] == 1 && d[3] == 0x5c);
        assert(check_frame(d, (size_t)len));
        assert(mock_out_count < 8); /* An unexpected continuing loop fails locally. */
        mock_addresses[mock_out_count] = u32le(d + 4);
        mock_ends[mock_out_count] = u32le(d + 8);
        mock_out_count++;
        *n = len;
        return 0;
    }
    uint8_t kind = mock_mode == SHORT_16 ? 0x08 : mock_mode == SHORT_262 ? 0x10 : 0x01;
    if (len == 1) { d[0] = kind; *n = 1; return 0; }
    assert(mock_out_count && len == reply_len_for_class(kind));
    memset(d, 0, (size_t)len);
    d[0] = mock_mode == WRONG_CLASS ? 0x08 : kind;
    d[1] = mock_mode == WRONG_HEADER ? 1 : 0;
    d[2] = 0xff;
    d[3] = mock_mode == WRONG_OPCODE ? 0x36 : 0x05;
    for (int i = 4; i < len - 2; i++)
        d[i] = payload_byte(mock_addresses[mock_out_count - 1], (unsigned)(i - 4));
    d[len - 2] = frame_checksum(d, (size_t)len);
    if (mock_mode == BAD_CHECKSUM) d[len - 2] ^= 1;
    *n = mock_mode == SHORT_TRANSFER ? 16 : len;
    return 0;
}

static void reset(enum reply_mode mode) {
    mock_mode = mode;
    mock_out_count = mock_control_count = 0;
    memset(mock_addresses, 0, sizeof(mock_addresses));
    memset(mock_ends, 0, sizeof(mock_ends));
    g_settle_ms = 0;
    g_quiet = 1;
}
static long filesize(const char *path) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return -1;
    assert(fseek(fp, 0, SEEK_END) == 0);
    long size = ftell(fp);
    assert(fclose(fp) == 0);
    return size;
}
static void check_payload(const char *path, uint32_t start, unsigned blocks) {
    FILE *fp = fopen(path, "rb");
    assert(fp);
    for (unsigned b = 0; b < blocks; b++)
        for (unsigned i = 0; i < BLOCK_DATA_LEN; i++)
            assert(fgetc(fp) == payload_byte(start + b * BLOCK_DATA_LEN, i));
    assert(fgetc(fp) == EOF);
    assert(fclose(fp) == 0);
}

int main(int argc, char **argv) {
    if (argc > 1) {
        int rc = svc_probe_main(argc, argv);
        if (mock_init_count) { fail("CLI reached libusb_init before rejecting arguments"); return 99; }
        return rc;
    }
    svc_t svc = { .h = NULL, .ep_out = 1, .ep_in = 0x81, .ifnum = 0 };
    assert(selftest() == 0);
    reset(FULL);
    assert(cmd_read(&svc, 0, "full-read.bin") == 0);
    assert(mock_out_count == 1 && mock_addresses[0] == 0 && mock_ends[0] == 1024);
    assert(filesize("full-read.bin") == 1024);
    check_payload("full-read.bin", 0, 1);
    reset(FULL);
    assert(cmd_dump(&svc, 1024, 2048, "full-dump.bin") == 0);
    assert(mock_out_count == 2 && mock_addresses[0] == 1024 && mock_addresses[1] == 2048);
    assert(mock_ends[0] == 2048 && mock_ends[1] == 3072);
    check_payload("full-dump.bin", 1024, 2);
    puts("PASS: full read/dump save exactly the received payload");

    for (enum reply_mode mode = SHORT_16; mode <= SHORT_TRANSFER; mode++) {
        remove("rejected-read.bin"); remove("rejected-dump.bin");
        reset(mode);
        assert(cmd_read(&svc, 0, "rejected-read.bin") != 0);
        assert(mock_out_count == 1 && filesize("rejected-read.bin") == -1);
        reset(mode);
        assert(cmd_dump(&svc, 0, 1024, "rejected-dump.bin") != 0);
        assert(mock_out_count == 1 && filesize("rejected-dump.bin") == 0);
    }
    puts("PASS: short replies and malformed blocks rejected without saving payload");

    const uint64_t invalid[][2] = {
        {0, 0}, {0, 1}, {0, 1025}, {1, 1024}, {0xfffffc00, 1},
        {0xfffffc00, 1024}, {0xfffff800, 2048}, {0x100000000ULL, 1024},
        {0, 0x100000000ULL}, {0, UINT64_MAX}, {UINT64_MAX, 1024}
    };
    for (unsigned i = 0; i < sizeof(invalid) / sizeof(invalid[0]); i++) {
        reset(FULL);
        assert(cmd_dump(&svc, invalid[i][0], invalid[i][1], "invalid-range.bin") != 0);
        assert(!mock_out_count && !mock_control_count && filesize("invalid-range.bin") == -1);
    }
    reset(FULL);
    assert(cmd_read(&svc, 0xfffffc00, "invalid-read.bin") != 0);
    assert(!mock_out_count && !mock_control_count && filesize("invalid-read.bin") == -1);
    assert(cmd_read(&svc, 0x100000000ULL, "invalid-read.bin") != 0);
    assert(!mock_out_count && !mock_control_count);
    puts("PASS: invalid/overflowing block ranges rejected before mock transport or output");

    reset(FULL);
    assert(cmd_dump(&svc, 0xfffff400, 2048, "near-end.bin") == 0);
    assert(mock_out_count == 2);
    assert(mock_addresses[0] == 0xfffff400 && mock_ends[0] == 0xfffff800);
    assert(mock_addresses[1] == 0xfffff800 && mock_ends[1] == 0xfffffc00);
    check_payload("near-end.bin", 0xfffff400, 2);
    assert(!mock_init_count);
    puts("PASS: final representable aligned end stops after two blocks without wrapping");
    puts("OFFLINE REGRESSION PASS (no libusb library, enumeration, open, or device I/O)");
    return 0;
}
