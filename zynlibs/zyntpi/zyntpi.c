/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Timed parameter input writer (zyntpi)
 *
 * Creates the shared memory area of jalv's timed automation (tpi.h) as a
 * memfd and writes records to its rings, for Python (ctypes): the ring's
 * write index must be published after the records with release order,
 * which Python can't do (ARM reorders stores).
 *
 * Copyright (C) 2026 Hannes Janetzek
 *
 * ******************************************************************
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License as
 * published by the Free Software Foundation; either version 2 of
 * the License, or any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU General Public License for more details.
 *
 * For a full copy of the GNU General Public License see the LICENSE.txt file.
 *
 * ******************************************************************
 */

#define _GNU_SOURCE

#include "tpi.h"

#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

typedef struct {
	int fd;              // the memfd, -1 once closed
	size_t size;
	tpi_header* hdr;
	uint32_t id;         // our writer id (pid)
} zyntpi_t;

/** @brief Create an area: a memfd of tpi_area_size(capacity) bytes, initialised
 *  @param capacity Records per ring, a power of 2 (0: TPI_DEFAULT_CAPACITY)
 *  @retval void* A handle, or NULL
 */
void* zyntpi_create(uint32_t capacity) {
	if (!capacity)
		capacity = TPI_DEFAULT_CAPACITY;
	const size_t size = tpi_area_size(capacity);
	const int fd = memfd_create("jalv-tpi", MFD_CLOEXEC);
	if (fd < 0)
		return NULL;
	if (ftruncate(fd, (off_t)size)) {
		close(fd);
		return NULL;
	}
	void* mem = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (mem == MAP_FAILED) {
		close(fd);
		return NULL;
	}
	// A new memfd reads as zeros
	if (tpi_init(mem, size, capacity)) {
		munmap(mem, size);
		close(fd);
		return NULL;
	}
	zyntpi_t* t = (zyntpi_t*)calloc(1, sizeof(zyntpi_t));
	if (!t) {
		munmap(mem, size);
		close(fd);
		return NULL;
	}
	t->fd = fd;
	t->size = size;
	t->hdr = (tpi_header*)mem;
	t->id = (uint32_t)getpid();
	return t;
}

/** @brief The memfd (to pass to jalv: --automation-fd), -1 once closed */
int zyntpi_fd(void* handle) {
	return handle ? ((zyntpi_t*)handle)->fd : -1;
}

/** @brief Close our fd (the mapping stays): after jalv has inherited it */
void zyntpi_close_fd(void* handle) {
	zyntpi_t* t = (zyntpi_t*)handle;
	if (t && t->fd >= 0) {
		close(t->fd);
		t->fd = -1;
	}
}

/** @brief Unmap and free the area */
void zyntpi_free(void* handle) {
	zyntpi_t* t = (zyntpi_t*)handle;
	if (!t)
		return;
	zyntpi_close_fd(t);
	munmap(t->hdr, t->size);
	free(t);
}

/** @brief Claim a ring for this process (one writer per ring)
 *  @retval int 0 on success, -1 if another writer has it
 */
int zyntpi_claim(void* handle, uint32_t slot) {
	zyntpi_t* t = (zyntpi_t*)handle;
	return t ? tpi_claim(t->hdr, slot, t->id) : -1;
}

/** @brief Write records (tpi_event, 32 bytes each) to a claimed ring
 *  @param records n records, packed
 *  @retval uint32_t The number written (the rest didn't fit: dropped, counted)
 */
uint32_t zyntpi_write(void* handle, uint32_t slot, const void* records, uint32_t n) {
	zyntpi_t* t = (zyntpi_t*)handle;
	if (!t || slot >= TPI_WRITERS)
		return 0;
	return tpi_write(tpi_view(t->hdr, slot), (const tpi_event*)records, n);
}

/** @brief The reader's number of targets (0: no reader attached yet) */
uint32_t zyntpi_n_targets(void* handle) {
	zyntpi_t* t = (zyntpi_t*)handle;
	return t ? atomic_load(&t->hdr->n_targets) : 0;
}

/** @brief The reader's cycle counter (a watchdog: it stops when the reader does) */
uint32_t zyntpi_reader_alive(void* handle) {
	zyntpi_t* t = (zyntpi_t*)handle;
	return t ? atomic_load(&t->hdr->reader_alive) : 0;
}

/** @brief A ring's counters: claimed, write_idx, read_idx, dropped, late, applied
 *  @param out 6 values
 *  @retval int 0, -1 on a bad slot
 */
int zyntpi_ring_stats(void* handle, uint32_t slot, uint32_t* out) {
	zyntpi_t* t = (zyntpi_t*)handle;
	if (!t || slot >= TPI_WRITERS || !out)
		return -1;
	const tpi_ring* r = &t->hdr->rings[slot];
	out[0] = atomic_load(&r->claimed);
	out[1] = atomic_load(&r->write_idx);
	out[2] = atomic_load(&r->read_idx);
	out[3] = atomic_load(&r->dropped);
	out[4] = atomic_load(&r->late);
	out[5] = atomic_load(&r->applied);
	return 0;
}

/** @brief CLOCK_MONOTONIC in microseconds (the records' clock) */
uint64_t zyntpi_monotonic_us(void) {
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint64_t)ts.tv_sec * 1000000u + (uint64_t)ts.tv_nsec / 1000u;
}

/** @brief The record size this library was built with (the Python side checks it) */
uint32_t zyntpi_record_size(void) {
	return (uint32_t)sizeof(tpi_event);
}

/** @brief The format version (TPI_VERSION) */
uint32_t zyntpi_version(void) {
	return TPI_VERSION;
}
