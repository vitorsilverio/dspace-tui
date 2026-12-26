#!/bin/bash
set -e
/dspace/bin/dspace database migrate
/dspace/bin/dspace create-administrator -e admin@example.org -f Test -l Admin -p admin -c en
# Only the first time, so that a restart doesn't add everything again
if [ ! -f /tmp/structure.xml ]; then
  /dspace/bin/dspace structure-builder -f /structure.xml -o /tmp/structure.xml -e admin@example.org
fi
if [ -f /dspace/webapps/server-boot.jar ]; then
  exec java -jar /dspace/webapps/server-boot.jar
fi
# DSpace 7 runs in Tomcat
exec catalina.sh run
