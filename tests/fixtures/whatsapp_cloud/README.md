# Synthetic Cloud API webhook payloads (RR-18)

Hand-written from the shape in Meta's documentation as remembered; none was captured from a real account.
Every number, id and name is synthetic: the phone number id `000000000000001`, the business account id
`000000000000002`, the business number `910000000199` and the owner `910000000101` (the seed owner
Rohan Mehta's synthetic mobile `+910000000101` without the plus). Message ids starting `wamid.MOCK-` are
the ones the local mock server (`app/channel/mock_cloud_server.py`) hands out, in order from 000001;
`biz_opaque_callback_data` `msg:1` points at the first stored message of a fresh test database.

The field names are open items: see docs/whatsapp-go-live.md, section 11.
