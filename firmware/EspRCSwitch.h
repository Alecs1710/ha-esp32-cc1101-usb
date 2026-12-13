#ifndef _ESP_RCSWITCH_H_
#define _ESP_RCSWITCH_H_

#include <Arduino.h>

#define ESP_RCSWITCH_MAX_CHANGES 136

struct HighLow {
  uint8_t high;
  uint8_t low;
};

struct RCSwitchProtocol {
  uint16_t pulseLength;
  HighLow syncFactor;
  HighLow zero;
  HighLow one;
  bool invertedSignal;
};

// A received code, with everything about it from the same frame.
struct ReceivedCode {
  uint64_t value;
  unsigned int bits;
  unsigned int pulseLength;
  unsigned int protocol;
  bool inverted;        // each bit starts with the carrier off
  unsigned int changes; // how many timings
  unsigned int timings[ESP_RCSWITCH_MAX_CHANGES];
};

class EspRCSwitch {
public:
  EspRCSwitch();

  void enableReceive(int interruptPin);
  void enableReceive();
  void disableReceive();
  bool take(ReceivedCode& code);
  bool rawAvailable();
  void resetRawAvailable();
  bool isReceiving();

  unsigned int getRawChangeCount();
  unsigned int* getRawTimings();

  void enableTransmit(int nTransmitterPin);
  void disableTransmit();
  void setProtocol(int number, int pulseLength, bool inverted);
  void setRepeatTransmit(int nRepeatTransmit);
  void setReceiveTolerance(int nPercent);
  void setSeparationLimit(unsigned int limitMicros);

  void send(uint64_t code, unsigned int length);
  void send(const char* sCodeWord);
  void sendTriState(const char* sCodeWord);

  static void IRAM_ATTR handleInterrupt();

private:
  static bool IRAM_ATTR receiveProtocol(const int p, unsigned int changeCount);
  void transmit(HighLow pulses);

  int nReceiverInterrupt;
  int nTransmitterPin;
  int nRepeatTransmit;
  RCSwitchProtocol protocol;

  static int nReceiveTolerance;
  static unsigned int nSeparationLimit;
  static ReceivedCode received; // value is 0 when there is none. Written by the interrupt; read it with take()
  static volatile unsigned int timings[ESP_RCSWITCH_MAX_CHANGES];
  static volatile bool bRawAvailable;
  static volatile unsigned int nRawChangeCount;
  static volatile unsigned int rawTimings[ESP_RCSWITCH_MAX_CHANGES];
  static volatile bool bReceiving;
  static volatile unsigned long lastEdgeMicros;
};

#endif // _ESP_RCSWITCH_H_
