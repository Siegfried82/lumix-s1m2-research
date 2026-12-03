/* Compile-only declarations for the offline tests. No USB implementation or
 * library is present: offline_test.c supplies every symbol locally. */
#ifndef SVC_PROBE_TEST_LIBUSB_H
#define SVC_PROBE_TEST_LIBUSB_H

#include <stdint.h>
#include <sys/types.h>

#define LIBUSB_TRANSFER_TYPE_BULK 2
typedef struct libusb_context libusb_context;
typedef struct libusb_device libusb_device;
typedef struct libusb_device_handle libusb_device_handle;

struct libusb_endpoint_descriptor {
    uint8_t bEndpointAddress, bmAttributes;
};
struct libusb_interface_descriptor {
    uint8_t bInterfaceNumber, bInterfaceClass, bInterfaceSubClass;
    uint8_t bInterfaceProtocol, bNumEndpoints;
    const struct libusb_endpoint_descriptor *endpoint;
};
struct libusb_interface {
    const struct libusb_interface_descriptor *altsetting;
};
struct libusb_config_descriptor {
    uint8_t bConfigurationValue, bNumInterfaces;
    const struct libusb_interface *interface;
};
struct libusb_device_descriptor {
    uint16_t idVendor, idProduct;
};

int libusb_init(libusb_context **ctx);
void libusb_exit(libusb_context *ctx);
ssize_t libusb_get_device_list(libusb_context *ctx, libusb_device ***list);
void libusb_free_device_list(libusb_device **list, int unref_devices);
int libusb_get_device_descriptor(libusb_device *dev, struct libusb_device_descriptor *desc);
int libusb_get_active_config_descriptor(libusb_device *dev, struct libusb_config_descriptor **config);
void libusb_free_config_descriptor(struct libusb_config_descriptor *config);
uint8_t libusb_get_bus_number(libusb_device *dev);
uint8_t libusb_get_device_address(libusb_device *dev);
int libusb_open(libusb_device *dev, libusb_device_handle **handle);
void libusb_close(libusb_device_handle *handle);
int libusb_claim_interface(libusb_device_handle *handle, int interface_number);
int libusb_release_interface(libusb_device_handle *handle, int interface_number);
int libusb_set_auto_detach_kernel_driver(libusb_device_handle *handle, int enable);
const char *libusb_error_name(int error_code);
int libusb_control_transfer(libusb_device_handle *handle, uint8_t request_type, uint8_t request,
                            uint16_t value, uint16_t index, unsigned char *data,
                            uint16_t length, unsigned int timeout);
int libusb_bulk_transfer(libusb_device_handle *handle, unsigned char endpoint,
                        unsigned char *data, int length, int *transferred, unsigned int timeout);
#endif
