#!/bin/bash
set -e
cd /dspace/config
# Turns on what DSpace ships in comments: the steps for COAR Notify, for Creative Commons and for what the publisher allows,
# which had another name before DSpace 10, and the one for the address of the page of a person
steps='coarnotify\|cclicense\|opfPolicies\|sherpaPolicies\|custom-url'
sed -i "/submission-process name=\"\(traditional\|Person\|admin-person-edit\)\"/,/<\/submission-process>/ \
  s#<!-- *\(<step id=\"\($steps\)\"/>\) *-->#\1#" item-submission.xml
if [ ! -f /tmp/configured ]; then
  # Items only get a DOI when someone asks for it. Nothing sends them to DataCite
  sed -i '/<\/beans>/d' spring/api/identifier-service.xml
  cat >> spring/api/identifier-service.xml <<'XML'
  <bean id="org.dspace.identifier.DOIIdentifierProvider" class="org.dspace.identifier.VersionedDOIIdentifierProvider">
    <property name="configurationService" ref="org.dspace.services.ConfigurationService"/>
    <property name="DOIConnector" ref="org.dspace.identifier.doi.DOIConnector"/>
    <property name="filter" ref="type_filter"/>
  </bean>
  <bean id="org.dspace.identifier.doi.DOIConnector" class="org.dspace.identifier.doi.DataCiteConnector">
    <property name="DATACITE_SCHEME" value="http"/>
    <property name="DATACITE_HOST" value="services"/>
    <property name="DATACITE_DOI_PATH" value="/doi/"/>
    <property name="DATACITE_METADATA_PATH" value="/metadata/"/>
    <property name="disseminationCrosswalkName" value="DataCite"/>
  </bean>
</beans>
XML
  # Looks for the ISSN where the form of a submission has it, as newer versions do
  if [ -f spring/api/sherpa.xml ] && ! grep -q dc.identifier.issn spring/api/sherpa.xml; then
    sed -i 's#<value>creativeworkseries.issn</value>#&<value>dc.identifier.issn</value>#' spring/api/sherpa.xml
  fi
  # Fills the ORCID queue when an item changes, which DSpace 7 to 9 don't do by default
  sed -i '/^event.dispatcher.default.consumers/{/orcidqueue/!s/$/, orcidqueue/}' dspace.cfg
  # Lets the REST API run the script that looks for suggestions, which is only for the command line. DSpace 7 has none
  sed -i '/<\/beans>/d' spring/rest/scripts.xml
  sed -n '/<bean id="import-\(openaire\|loader\)-suggestions"/,/<\/bean>/p' spring/api/scripts.xml \
    | sed 's/<bean /<bean primary="true" /; s/Cli\(ScriptConfiguration\)\?"/\1"/' >> spring/rest/scripts.xml
  echo '</beans>' >> spring/rest/scripts.xml
  # A field with others inside, which are in a form of their own
  sed -i '/<form-definitions>/r /dev/stdin' submission-forms.xml <<'XML'
  <form name="traditionalpagetwo-dc-contributor-editor">
    <row>
      <field>
        <dc-schema>dc</dc-schema><dc-element>contributor</dc-element><dc-qualifier>editor</dc-qualifier>
        <repeatable>false</repeatable><label>Editor</label><input-type>onebox</input-type>
        <hint>Enter the name of the editor.</hint><required>You must enter a name.</required>
      </field>
      <field>
        <dc-schema>oairecerif</dc-schema><dc-element>editor</dc-element><dc-qualifier>affiliation</dc-qualifier>
        <repeatable>false</repeatable><label>Affiliation</label><input-type>onebox</input-type>
        <hint>Enter where the editor works.</hint><required></required>
      </field>
    </row>
  </form>
XML
  sed -i '/<form name="traditionalpagetwo">/r /dev/stdin' submission-forms.xml <<'XML'
    <row>
      <field>
        <dc-schema>dc</dc-schema><dc-element>contributor</dc-element><dc-qualifier>editor</dc-qualifier>
        <repeatable>true</repeatable><label>Editors</label><input-type>inline-group</input-type>
        <hint>Enter the editors and where each one works.</hint><required></required>
      </field>
    </row>
XML
  touch /tmp/configured
fi

/dspace/bin/dspace database migrate
/dspace/bin/dspace create-administrator -e admin@example.org -f Test -l Admin -p admin -c en
# The entity types, such as Person and Publication
/dspace/bin/dspace initialize-entities -f /dspace/config/entities/relationship-types.xml
if [ -f /dspace/webapps/server-boot.jar ]; then
  exec java -jar /dspace/webapps/server-boot.jar
fi
# DSpace 7 runs in Tomcat
exec catalina.sh run
