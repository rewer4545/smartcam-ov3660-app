# Hướng dẫn tái lập 3 bài test C++ trên máy tính

Thư mục `tests/` chứa 3 tệp kiểm thử độc lập cho các header firmware C++11 trong `firmware/OV3660_P1/`:

1. `tests/output_guard.cpp` — kiểm tra `output_lease.h` (không cần thư viện ngoài).
2. `tests/config_store.cpp` — kiểm tra `config_store.h` (cần `cJSON.h` và `cJSON.c`).
3. `tests/discovery.cpp` — kiểm tra `discovery_protocol.h` (cần `cJSON.h`, `cJSON.c` và OpenSSL `libcrypto` cho `HMAC-SHA256` + `CRYPTO_memcmp`).

## Nguồn `cJSON` đính kèm
Để tái lập kết quả không phụ thuộc vào bộ SDK ESP-IDF của máy biên dịch, gói này đính kèm bản nguồn chính thức **DaveGamble/cJSON v1.7.18** (giấy phép MIT, ghi rõ trong đầu tệp) tại `tests/third_party/cJSON/cJSON.h` và `tests/third_party/cJSON/cJSON.c`.

Ngoài ra, bạn cũng có thể dùng trực tiếp `libcjson-dev` của hệ điều hành hoặc header `cJSON` nằm sẵn trong ESP32 Arduino core (`esp32-arduino-libs/.../esp32s3/include/json/cJSON`).

## Lệnh chạy trên Linux / macOS (đã có `g++` và `libssl-dev`)
Chạy từ thư mục gốc dự án:

```bash
# 1. output_guard
g++ -std=c++11 -Wall -Wextra -pedantic -I firmware/OV3660_P1 tests/output_guard.cpp -o /tmp/output_guard && /tmp/output_guard

# 2. config_store (dùng cJSON đính kèm)
gcc -std=c99 -O1 -c tests/third_party/cJSON/cJSON.c -o /tmp/cJSON.o
g++ -std=c++11 -Wall -Wextra -pedantic -I tests/third_party/cJSON tests/config_store.cpp /tmp/cJSON.o -o /tmp/config_store && /tmp/config_store

# 3. discovery (dùng cJSON đính kèm + OpenSSL libcrypto)
g++ -std=c++11 -Wall -Wextra -pedantic -I tests/third_party/cJSON tests/discovery.cpp /tmp/cJSON.o -lcrypto -o /tmp/discovery && /tmp/discovery
```

## Lệnh chạy trên Windows (MinGW-w64 / MSYS2)
- Nếu dùng MSYS2 MinGW64 (có cài gói `mingw-w64-x86_64-openssl`), chạy tương tự lệnh Linux với đuôi `.exe`.
- Nếu chỉ cài WinLibs GCC không kèm OpenSSL, hai test `output_guard.cpp` và `config_store.cpp` biên dịch trực tiếp bằng `tests/third_party/cJSON`; riêng `discovery.cpp` cần cài thêm OpenSSL headers/libs (`libcrypto`).
