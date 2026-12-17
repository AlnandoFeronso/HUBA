//
// Created by pawci on 17.12.2026.
//

#ifndef EMULATOR_STRUCTS_H
#define EMULATOR_STRUCTS_H
#include <stdint.h>

#define MAX_N 1024
#define MAX_K 8
#define MAX_COLORS 32
#define MAX_DEG 255
#define BANK_ROWS 256
#define BANK_EDGES 2048
#define LUT_DEPTH 512

struct problem_package {
	uint16_t n; // number of p-bits
	uint16_t num_colours; // number of colours C
	uint32_t* offsets; // p-bit i owns entries offsets[i] … offsets[i+1]−1
	uint16_t* neighbours; // neighbour j of each entry
	int8_t* weights; // J_ij of each entry
	int16_t* h; // bias
	uint8_t* colour; // colour

	// answer in problem units = scale·E + offset (PC only)
	_Float64 scale; // todo czy moze double???
	_Float64 offset; // todo czy moze double???
};

struct device_image {

};

struct registers {
	uint32_t ID;
	uint32_t VERSION;

	uint32_t CAPS0;
	uint32_t CAPS1;
	uint32_t CAPS2;

	uint32_t SCRATCH;
	uint32_t CTRL;
	uint32_t STATUS;

	uint32_t SWEEPS;
	uint32_t N;
	uint32_t NUM_COLORS;
	uint32_t LUT_SHIFT;

	uint32_t SEED_IDX;
	uint32_t SEED;

	uint32_t W_ADDR;
	uint32_t W_DATA;

	int32_t E_CUR;
	int32_t BEST_E;

	uint32_t BEST_SWEEP;
	uint32_t SWEEPS_DONE;
	uint32_t SWEEP_TOTAL;
	uint32_t FLIP_COUNT;

	uint32_t CYCLES_LO;
	uint32_t CYCLES_HI;
	uint32_t LINK_ERRS;

	uint32_t BEST_STATE[MAX_N / 32];
};

struct memory {
	uint32_t* rows[MAX_K]; // Region 0x00
	uint32_t* offs[MAX_K]; // Region 0x01
	uint32_t* edges[MAX_K]; // Region 0x02
	uint32_t* crow[MAX_K]; // Region 0x03
	uint32_t* lut; // Region 0x10
	uint32_t state[MAX_N / 32]; // Region 0x11
};

struct UART_link_request {
	uint8_t selector; // A5 => request
	uint8_t SEQ;
	uint8_t CMD; // bit 0: 1 write, 0 read. Bit 1: address increases after each word.
	uint8_t ADDR;
	uint8_t LEN;
	uint32_t* data; // Present only for write requests
	uint16_t CRC16; // CRC-16/CCITT-FALSE
};

struct UART_link_response {
	int8_t selector; // 5A => response
	int8_t SEQ;
	uint8_t RESP;
	uint8_t LEN;
	uint32_t* data; // Present only for read responses
	uint16_t CRC16; // CRC-16/CCITT-FALSE
};

#define UART_RESP_OK          0x00
#define UART_RESP_BAD_CRC     0x01
#define UART_RESP_BAD_CMD     0x02
#define UART_RESP_BAD_ADDR    0x03
#define UART_RESP_BUSY        0x04

#endif //EMULATOR_STRUCTS_H
