# References and prior art

Normative algorithm references (TACR's own encoding is defined in WIRE_FORMAT):

* NIST FIPS 180-4, Secure Hash Standard, SHA-256. https://csrc.nist.gov/pubs/fips/180-4/upd1/final ; validation vectors: https://csrc.nist.gov/projects/cryptographic-algorithm-validation-program/secure-hashing
* CRC-32C (Castagnoli): RFC 3720 §12.1 / Appendix B, https://www.rfc-editor.org/rfc/rfc3720 ; RFC 4960 Appendix B, https://www.rfc-editor.org/rfc/rfc4960 (historical SCTP document; polynomial/algorithm reference, not its checksum field encoding); current SCTP RFC 9260 Appendix A, https://www.rfc-editor.org/rfc/rfc9260 . TACR encodes CRC numeric value big-endian.
* RFC 2119 and RFC 8174, requirements terminology: https://www.rfc-editor.org/rfc/rfc2119 and https://www.rfc-editor.org/rfc/rfc8174 .

Informative prior art:

* CCSDS 727.0-B-5, CFDP, July 2020, sections 4.6.4 and 4.7 (selective retransmission and positive acknowledgment). https://ccsds.org/Pubs/727x0b5e1.pdf ; catalog https://ccsds.org/view/sis/ . TACR does not implement CFDP.
* BitTorrent BEP 3 and BEP 52, pieces/block requests and independent integrity: https://www.bittorrent.org/beps/bep_0003.html and https://www.bittorrent.org/beps/bep_0052.html .
* RFC 8949 §10, general decoder safety and resource exhaustion considerations (TACR does not use CBOR): https://www.rfc-editor.org/rfc/rfc8949.html#section-10 .
* Yamcs CFDP implementation notes, illustrative retry lifecycle: https://docs.yamcs.org/yamcs-server-manual/services/instance/cfdp/ .

The algorithms, completion patterns and generic decoder-safety guidance are established; the specific TACR wire format, capacity constraints, and state machine are original draft design choices. No source-code adoption, standards certification, exhaustive novelty claim or security audit is asserted.
