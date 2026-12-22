#!/usr/bin/env bash
# Cold-resets Target Node 1's BMC via ipmitool.
ipmitool -I lanplus -H 172.28.123.46 -U ADMIN -P ADMIN mc reset cold
