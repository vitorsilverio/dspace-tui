"""The other services that DSpace talks to: ORCID, OpenAIRE, Crossref, Creative Commons, Open Policy Finder, an OAI-PMH
server and the inbox of COAR Notify.

They know only what the tests need. Most of it comes from the tests of dspace-client.
"""

import json
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

ORCID_TOKEN = {
    "access_token": "test",
    "token_type": "bearer",
    "refresh_token": "test",
    "expires_in": 600,
    "scope": "/authenticate /read-limited /activities/update /person/update",
    "name": "Jane Doe",
}
# OpenAIRE finds the same publication for every author
OPENAIRE = """<response><header><total>1</total></header><results><result>
<header xmlns:dri="http://www.driver-repository.eu/namespace/dri">
<dri:objIdentifier>doi_________::{id}</dri:objIdentifier></header>
<metadata><oaf:entity xmlns:oaf="http://namespace.openaire.eu/oaf"><oaf:result>
<title classid="main title">Suggested publication</title><creator>{author}</creator>
<relevantdate classid="issued">2020-01-31</relevantdate>
</oaf:result></oaf:entity></metadata>
</result></results></response>"""
CROSSREF = {
    "DOI": "10.1234/tides",
    "title": ["The tides of the south"],
    "author": [{"given": "Jane", "family": "Doe"}],
    "issued": {"date-parts": [[2021, 5]]},
    "type": "journal-article",
}
# Open Policy Finder knows one journal
POLICY = {
    "title": [{"title": "Journal of Tides"}],
    "issns": [{"issn": "1234-5679"}],
    "publishers": [{"publisher": {"name": [{"name": "Test Press"}]}}],
    "system_metadata": {"id": 1, "uri": "http://services:9000/policies/1"},
    "publisher_policy": [
        {
            "open_access_prohibited": "no",
            "urls": [{"url": "http://services:9000/rules", "description": "Rules for authors"}],
            "permitted_oa": [
                {
                    "article_version": ["accepted"],
                    "embargo": {"amount": 12, "units": "months"},
                    "conditions": ["The published source must be acknowledged"],
                    "location": {
                        "location_phrases": [{"phrase": "Institutional Repository"}, {"phrase": "Author's Homepage"}]
                    },
                    "license": [{"license_phrases": [{"phrase": "CC BY-NC"}]}],
                },
                {
                    "article_version": ["submitted"],
                    "location": {"location_phrases": [{"phrase": "Preprint Repository"}]},
                },
            ],
        }
    ],
}
# The API of Creative Commons, which newer versions of DSpace don't need any more
CC_LICENSES = (
    """<licenses><license id="standard">Creative Commons</license><license id="zero">CC0</license></licenses>"""
)
CC_FIELD = """<field id="commercial"><label xml:lang="en">Allow commercial uses of your work?</label>
<description xml:lang="en">With or without money.</description><type>enum</type>
<enum id="y"><label xml:lang="en">Yes</label><description xml:lang="en">Everyone may.</description></enum>
<enum id="n"><label xml:lang="en">No</label><description xml:lang="en">Only without money.</description></enum>
</field>"""
CC_NAMES = {"by": "Attribution 4.0", "by-nc": "Attribution-NonCommercial 4.0", "zero": "CC0 1.0 Universal"}
OAI_FORMATS = {
    "oai_dc": "http://www.openarchives.org/OAI/2.0/oai_dc/",
    "ore": "http://www.w3.org/2005/Atom",
}
OAI_HEADER = """<header><identifier>oai:example.org:1</identifier><datestamp>2020-01-31T00:00:00Z</datestamp>
<setSpec>articles</setSpec></header>"""
OAI_RECORD = f"""<record>{OAI_HEADER}<metadata>
<oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>Harvested publication</dc:title></oai_dc:dc></metadata></record>"""
OAI_ANSWERS = {
    "Identify": """<repositoryName>Test</repositoryName><protocolVersion>2.0</protocolVersion>
<earliestDatestamp>2020-01-01T00:00:00Z</earliestDatestamp><deletedRecord>no</deletedRecord>
<granularity>YYYY-MM-DDThh:mm:ssZ</granularity>""",
    "ListMetadataFormats": "".join(
        f"<metadataFormat><metadataPrefix>{name}</metadataPrefix><schema>{space}</schema>"
        f"<metadataNamespace>{space}</metadataNamespace></metadataFormat>"
        for name, space in OAI_FORMATS.items()
    ),
    "ListIdentifiers": OAI_HEADER,
    "ListRecords": OAI_RECORD,
    "GetRecord": OAI_RECORD,
}


def oai(query):
    verb = query["verb"][0]
    answer = f"<{verb}>{OAI_ANSWERS[verb]}</{verb}>"
    if query.get("set", ["articles"]) != ["articles"]:
        answer = '<error code="noRecordsMatch">There is no such set</error>'
    # DSpace finds the version of the protocol in the schemaLocation
    return f"""<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
xsi:schemaLocation="http://www.openarchives.org/OAI/2.0/ http://www.openarchives.org/OAI/2.0/OAI-PMH.xsd"><responseDate>2030-01-01T00:00:00Z</responseDate>
<request>http://services:9000/oai</request>{answer}</OAI-PMH>"""


def creative_commons(path, query):
    if path == "/cc/license/standard":
        return f"""<licenseclass id="standard"><label xml:lang="en">Creative Commons</label>{CC_FIELD}</licenseclass>"""
    if path == "/cc/license/zero":
        return """<licenseclass id="zero"><label xml:lang="en">CC0</label></licenseclass>"""
    if path == "/cc/details":
        return cc_result(query["license-uri"][0])
    return CC_LICENSES


def cc_result(uri):
    return f"""<result><license-uri>{uri}</license-uri><license-name>{CC_NAMES[uri.split("/")[4]]}</license-name>
<rdf><rdf:RDF xmlns="http://creativecommons.org/ns#" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<License rdf:about="{uri}"/></rdf:RDF></rdf></result>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if url.path == "/openaire":
            found = query.get("page", ["1"]) == ["1"]
            author = escape(query.get("author", ["Doe, Jane"])[0])
            self.send_body(OPENAIRE.format(id="1", author=author) if found else "<response/>", "application/xml")
        elif url.path == "/oai":
            self.send_body(oai(query), "text/xml")
        elif url.path.startswith("/cc/"):
            self.send_body(creative_commons(url.path, query), "text/xml")
        elif url.path == "/policies":
            self.send_json({"items": [POLICY] if "1234-5679" in str(query) else []})
        elif url.path == "/crossref":
            self.send_json({"status": "ok", "message": {"total-results": 1, "items": [CROSSREF]}})
        elif url.path.startswith("/crossref/"):
            # One of them, by its DOI
            self.send_json({"status": "ok", "message": CROSSREF})
        else:
            self.send_error(404)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/orcid/token":
            code = parse_qs(body.decode()).get("code", [""])[0]
            if code == "wrong":
                self.send_json({"error": "invalid_grant", "error_description": "Invalid authorization code"}, 400)
            else:
                # The code is the ORCID iD, so that each test can have its own
                self.send_json({**ORCID_TOKEN, "orcid": code})
        elif self.path.startswith("/orcid/api/"):
            # DSpace takes the number of the new record from the address
            self.send_response(201)
            self.send_header("Location", f"http://services:9000{self.path}/1234")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.startswith("/cc/details"):
            self.do_GET()
        elif self.path == "/cc/license/zero/issue":
            self.send_body(cc_result("http://creativecommons.org/publicdomain/zero/1.0/"), "text/xml")
        elif self.path == "/cc/license/standard/issue":
            kind = "by-nc" if b"<commercial>n<" in body else "by"
            self.send_body(cc_result(f"http://creativecommons.org/licenses/{kind}/4.0/"), "text/xml")
        elif self.path == "/orcid/revoke":
            self.send_json({})
        elif self.path == "/inbox":
            self.send_json({}, 202)
        else:
            self.send_error(404)

    def do_DELETE(self):
        self.send_response(204)
        self.end_headers()

    def send_json(self, data, status=200):
        self.send_body(json.dumps(data), "application/json", status)

    def send_body(self, text, content_type, status=200):
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


ThreadingHTTPServer(("", 9000), Handler).serve_forever()
