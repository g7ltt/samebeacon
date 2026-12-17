A National Weather Service SAME/CAP message bridge to AX.25 packet radio.

This is a python script that polls the National Weather Service web site for CAP alerts relevant to your neighbourhood which then creates a, AX.25 packet radio message for onward transmission to your local packet network.

The message can be sent either directly via a packet modem speaking the KISS protocol or via an AXUDP link to an existing packet station such as those using BPQ or JNOS etc.

While it was written to use on a Linux host, being python it *should* run on any platform. It has only been tested on a Debian LXC container and an M4 Mac Mini. Let me know if you are successful in running it on your xxxxxx box. 

Dec 16 17:45:48 packet systemd[1]: Started samebeacon.service - samebeacon NWS SAME to AX.25 bridge.
Dec 16 17:45:48 packet python3[3811]: ===================================================================================================
Dec 16 17:45:48 packet python3[3811]: NWS SAME to AX.25 Bridge. (C) Mark Phillips, NI2O. 12/2026. Licensed under the GNU GPL v3 or later.
Dec 16 17:45:48 packet python3[3811]: ===================================================================================================
Dec 16 18:08:45 packet python3[3811]: 2026-12-16 18:08:45,175 INFO TX [jnos-axudp] NWS Wind Advisory Atlantic; Cape May; Atlantic+ until 161900EST

A full README doc is available as well as a .service script allowing operation in the background of your machine.
