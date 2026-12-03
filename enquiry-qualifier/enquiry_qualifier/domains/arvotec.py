"""Domain pack for the GAIK hackathon UC9 data: Arvotec Oy (fictional technical building services).

Catalogue rules encoded here come from Arvotec_service_catalogue_2027.pdf:
* Not offered: emergency plumbing or electrical repairs, design of new buildings, cleaning services
  other than ventilation ducts, work outside Finland. Service area: southern and central Finland.
* S-EA >= 1,000 m2 · S-AS mandatory if built < 1994 · S-TH season Nov-Mar · S-VD mechanical
  ventilation · S-PV roof >= 100 m2 · S-HM Uusimaa and Pirkanmaa only.
Emails are Finnish or English, so keywords and patterns cover both.
"""
from __future__ import annotations

import re
from typing import Optional

from ..models import (CatalogueService, Customer, Enquiry, EnquiryAnalysis, ExtractedFact, Flag,
                      ServiceSuggestion)
from . import Domain

# ---------- catalogue wording -> canonical fact keys ------------------------------------------

LABEL_ALIASES = {
    "building type": "building_type",
    "gross floor area m²": "floor_area_m2",
    "floor area": "floor_area_m2",
    "year built": "year_built",
    "year built (must be < 1994 for mandatory)": "year_built",
    "energy consumption for the last 12 months": "energy_consumption_12m",
    "heating system": "heating_system",
    "scope (whole building or part)": "survey_scope",
    "reason (sale, renovation, indoor air)": "survey_reason",
    "address": "address",
    "street address": "address",
    "symptoms/complaints": "symptoms",
    "earlier surveys": "earlier_surveys",
    "permission for structural openings": "structural_openings_permission",
    "renovation scope": "renovation_scope",
    "samples allowed": "samples_allowed",
    "preferred timing": "preferred_timing",
    "number of apartments/rooms or m²": "size_apartments_or_m2",
    "ventilation type (supply/exhaust or exhaust only)": "ventilation_type",
    "ventilation type": "ventilation_type",
    "last cleaning year": "last_cleaning_year",
    "roof area and type": "roof_area_and_type",
    "roof orientation": "roof_orientation",
    "annual electricity consumption": "annual_electricity",
    "grid connection size": "grid_connection",
    "building list": "building_list",
    "equipment list": "equipment_list",
    "current contract end date": "contract_end_date",
    "required response time": "response_time",
    "customer details": "customer_details",
}

QUESTIONS = {  # key -> (English, Finnish)
    "building_type": ("What type of building is it (e.g. office, warehouse, apartment building)?",
                      "Minkä tyyppinen rakennus on kyseessä (esim. toimisto, varasto, kerrostalo)?"),
    "floor_area_m2": ("What is the floor area (m²) of the building or the area in scope?",
                      "Mikä on rakennuksen tai tutkittavan alueen pinta-ala (m²)?"),
    "year_built": ("In which year was the building built?", "Minä vuonna rakennus on rakennettu?"),
    "energy_consumption_12m": ("Could you send the heat, electricity and water consumption for the last 12 months?",
                               "Voisitteko lähettää lämmön, sähkön ja veden kulutustiedot viimeiseltä 12 kuukaudelta?"),
    "heating_system": ("What is the heating system (e.g. district heating, ground source heat)?",
                       "Mikä on lämmitysjärjestelmä (esim. kaukolämpö, maalämpö)?"),
    "survey_scope": ("Should the survey cover the whole building or only part of it?",
                     "Koskeeko tutkimus koko rakennusta vai vain osaa siitä?"),
    "survey_reason": ("What is the reason for the survey (sale, renovation, indoor air)?",
                      "Mikä on tutkimuksen syy (myynti, peruskorjaus, sisäilma)?"),
    "address": ("What is the street address of the site?", "Mikä on kohteen katuosoite?"),
    "symptoms": ("What symptoms or complaints have occupants reported?",
                 "Millaisia oireita tai valituksia käyttäjät ovat ilmoittaneet?"),
    "earlier_surveys": ("Have earlier surveys been done (which and when)?",
                        "Onko kohteessa tehty aiempia tutkimuksia (mitä ja milloin)?"),
    "structural_openings_permission": ("Are we allowed to make structural openings?",
                                       "Saammeko tehdä rakenneavauksia?"),
    "renovation_scope": ("Which parts of the building does the renovation cover?",
                         "Mitä tiloja tai rakenteita peruskorjaus koskee?"),
    "samples_allowed": ("May we take material samples?", "Saammeko ottaa materiaalinäytteitä?"),
    "preferred_timing": ("When would you like the work to be done?",
                         "Mikä ajankohta teille sopisi?"),
    "size_apartments_or_m2": ("How many apartments or rooms are served, or what is the floor area (m²)?",
                              "Kuinka monta asuntoa tai huonetta järjestelmä palvelee, tai mikä on pinta-ala (m²)?"),
    "ventilation_type": ("Is the ventilation supply and exhaust, or exhaust only?",
                         "Onko ilmanvaihto koneellinen tulo- ja poisto vai pelkkä koneellinen poisto?"),
    "last_cleaning_year": ("When were the ducts last cleaned?", "Milloin kanavat on viimeksi puhdistettu?"),
    "roof_area_and_type": ("What is the roof area (m²) and roof type (flat, pitched...)?",
                           "Mikä on katon pinta-ala (m²) ja kattotyyppi (tasakatto, harjakatto...)?"),
    "roof_orientation": ("Which direction does the roof face?", "Mihin ilmansuuntaan katto on suunnattu?"),
    "annual_electricity": ("What is the building's annual electricity consumption?",
                           "Mikä on rakennuksen vuotuinen sähkönkulutus?"),
    "grid_connection": ("What is the size of the grid connection (main fuse, e.g. 3×63 A)?",
                        "Mikä on sähköliittymän koko (pääsulake, esim. 3×63 A)?"),
    "building_list": ("Which buildings should the maintenance contract cover?",
                      "Mitä rakennuksia huoltosopimuksen tulisi koskea?"),
    "equipment_list": ("Could you send a list of the equipment to be maintained?",
                       "Voisitteko lähettää luettelon huollettavista laitteista?"),
    "contract_end_date": ("When does your current maintenance contract end?",
                          "Milloin nykyinen huoltosopimuksenne päättyy?"),
    "response_time": ("What response time do you need for on-call cases?",
                      "Millaista vasteaikaa tarvitsette päivystystilanteissa?"),
    "customer_details": ("Please confirm your name, organisation, phone number and billing address.",
                         "Voisitteko vahvistaa nimenne, organisaationne, puhelinnumeronne ja laskutusosoitteen?"),
}

# ---------- service matching ---------------------------------------------------------------------

SERVICE_KEYWORDS = {
    "S-EA": [r"energiakatselmu\w*", r"energy audit", r"energiatehokkuu\w*", r"energiaselvity\w*"],
    "S-CS": [r"kuntotutkimu\w*", r"kuntoarvi\w*", r"condition survey", r"condition assessment"],
    "S-MS": [r"sisäilm\w*", r"indoor air", r"kosteu\w*", r"home\w* ", r"mould", r"mold", r"tunkka\w*",
             r"haju\w*", r"oire\w*"],
    "S-AS": [r"haitta-aine\w*", r"asbest\w*", r"hazardous material\w*", r"pcb"],
    "S-TH": [r"lämpökuvau\w*", r"thermal imaging", r"infrared", r"lämpökamer\w*"],
    "S-VD": [r"iv-kanav\w*", r"ilmanvaihtokanav\w*", r"kanavien puhdist\w*", r"duct cleaning", r"ventilation duct\w*",
             r"iv-puhdistu\w*", r"ilmanvaihdon säät\w*"],
    "S-PV": [r"aurinkovoim\w*", r"aurinkopaneel\w*", r"aurinkosähk\w*", r"solar", r"\bpv\b"],
    "S-HM": [r"huoltosopimu\w*", r"maintenance contract", r"lvi-huol\w*", r"hvac maintenance", r"kiinteistöhuol\w*"],
}
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÅÄÖ\"'(])|\n+")   # not after "approx. 4,000"
PAST = re.compile(r"\b(tehty|tehtiin|tehdyn|on tehty|done|was carried out|previous|aiemp\w*|aiemmin|tiivistelmä)\b", re.I)

# ---------- fact patterns (first match wins; group 1 = value) -----------------------------------

NUM = r"(\d{1,3}(?:[  ,.]\d{3})+|\d+(?:[.,]\d+)?)"
M2 = r"\s*(?:brm²|brm2|k-m²|m²|m2|sqm|neliö\w*)(?![a-z])"
MONTHS = (r"(?:tammi|helmi|maalis|huhti|touko|kesä|heinä|elo|syys|loka|marras|joulu)kuu\w*"
          r"|January|February|March|April|May|June|July|August|September|October|November|December")

PATTERNS: dict[str, list[str]] = {
    "building_type": [r"\b(toimisto- ja varastotil\w*|toimistorakennu\w*|varastorakennu\w*|omakotitalo\w*|rivitalo\w*"
                      r"|kerrostalo\w*|päiväkod\w*|seurakuntakeskuk\w*|koulu\w*|terminaal\w*|ravintola\w*"
                      r"|office building|warehouse|logistics terminal|terminal|detached house|apartment building"
                      r"|daycare centre|taloyhtiö\w*)\b"],
    "year_built": [r"(?:vuodelta|rakennettu(?: vuonna)?|valmistunut(?: vuonna)?|rakennusvuosi:?|built(?: in)?|year built:?)"
                   r"\s*(1[89]\d\d|20\d\d)"],
    "heating_system": [r"\b(kaukolämm\w*|kaukolämpö\w*|maalämp\w*|öljylämmity\w*|sähkölämmity\w*|district heating"
                       r"|ground source heat\w*|oil heating|electric heating)\b"],
    "survey_scope": [r"\b(koko rakennu\w*|whole building|part of the building|osa rakennuksesta)\b"],
    "survey_reason": [r"\b(myyn\w*|sale of the building|peruskorjau\w*|renovation|sisäilm\w*|indoor air)\b"],
    "address": [r"(?:osoite|address|street address)\s*[:\-]\s*([^\n]+?)(?=\.\s|\.?$)",
                r"(?<!Oy )(?<!Ab )\b([A-ZÅÄÖ][a-zåäö\-]+(?:tie|katu|kuja|polku|väylä|ranta|kaari|aukio|bulevardi)\s+\d+[A-Za-z]?"
                r"(?:\s*[A-Z]\s*\d+)?(?:,\s*(?:\d{5}\s+)?[A-ZÅÄÖ][a-zåäö]+)?)"],
    "symptoms": [r"([^.\n]*\b(?:haju\w*|oire\w*|tunkka\w*|musty|smell\w*|odou?r\w*|symptom\w*|allergi\w*|yskä\w*)[^.\n]*)"],
    "earlier_surveys": [r"\b(\w*tutkimu\w*|kuntoarvi\w*|survey|inspection)\b[^.\n]{0,25}?(?:on\s+)?"
                        r"(?:tehty|tehtiin|done|carried out|made)\s*(?:vuonna\s*|in\s*)?((?:19|20)\d\d)",
                        r"\b(ei (?:ole )?tehty aiempia tutkimuksia|no (?:earlier|previous) surveys?)\b"],
    "structural_openings_permission": [r"\b(luva\w* rakenneavauks\w*|lupa rakenneavauks\w*|rakenneavaukset (?:on |ovat )?sallittu\w*"
                                       r"|permission for (?:structural )?openings|structural openings (?:are )?(?:allowed|permitted))"],
    "renovation_scope": [r"(?:korjaus koskee|laajuus:?|renovation (?:covers|includes|scope:?))\s*([^.\n]+)"],
    "samples_allowed": [r"\b(näytteenotto on sallittu|näytteitä saa ottaa|samples? (?:are |may be |can be )?(?:allowed|taken))\b"],
    "preferred_timing": [rf"(?:sopisi|toivomme|toive\w*|preferred|timing|ajankohta)[^.\n]*?((?:{MONTHS})(?:\s+\d{{4}})?|viikolla\s*\d+|week\s*\d+)"],
    "size_apartments_or_m2": [r"\b(\d+)\s*(?:asuntoa|huoneistoa|apartments?|flats?|rooms?|huonetta)\b"],
    "ventilation_type": [r"\b(koneellinen tulo- ja poisto\w*|koneellinen poisto\w*|tulo-poisto\w*|painovoimai\w*"
                         r"|supply and exhaust(?: \(LTO\))?|exhaust only|mechanical exhaust|natural ventilation)"],
    "last_cleaning_year": [r"(?:puhdistettu|cleaned|puhdistus tehty)\s*(?:vuonna\s*|in\s*)?((?:19|20)\d\d)"],
    "roof_area_and_type": [rf"((?:flat|pitched|gable|tasa|harja|pulpetti|loiva)\w*[ -]?(?:roof|katto)\w*[^\n]{{0,25}}?{NUM}{M2})",
                           rf"((?:roof|katto|katon)\w*[^\n]{{0,25}}?{NUM}{M2})"],
    "roof_orientation": [r"\b(etelä\w*|south[\w-]*|lounai\w*|kaakko\w*|east[- ]west|itä-länsi\w*)\b"],
    "annual_electricity": [r"(?:annual electricity(?: consumption)?|sähkön vuosikulutus|sähkönkulutus|electricity consumption)"
                           r"[^\d\n]{0,20}(\d[\d,. ]*\s*(?:GWh|MWh|kWh))"],
    "grid_connection": [r"(?:connection|liittymä\w*|pääsulake\w*|main fuse)[^\d\n]{0,15}(\d\s*[x×]\s*\d+\s*A)\b",
                        r"\b(\d\s*[x×]\s*\d+\s*A)\b"],
    "building_list": [r"\bfor (?:our|the) ([A-ZÅÄÖ][\w\-]*(?: [\w\-]+){0,2} (?:terminal|building|office|warehouse|site))",
                      r"(?:kohde|kohteet|rakennukset)\s*:\s*([^\n.]+)"],
    "contract_end_date": [r"(?:contract|sopimu\w*)[^.\n]{0,40}?(?:ends?|päättyy|expires?)\s*(?:on\s*)?"
                          r"(\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2})"],
    "response_time": [r"(?:response time|vasteaika\w*)[^.\n]*?(\d+\s*(?:h|hours?|tuntia|tunnin|min\w*))"],
}

# ---------- business rules ----------------------------------------------------------------------------

SPAM = re.compile(r"(\bseo\b|page 1|google|guarantee[sd]?|unsubscribe|backlink|crypto|marketing package"
                  r"|dear sir/madam|per month|/month|website is not ranking)", re.I)
URGENT = re.compile(r"\b(urgent|asap|right now|immediately|today|kiireelli\w*|heti|tänään|akuutti\w*)\b", re.I)
SOON = re.compile(r"\b(pikaisesti|pian|as soon as possible|quickly)\b", re.I)
NOT_OFFERED = [
    (re.compile(r"\b(plumber|putkimie\w*|vesivuo\w*|vuotaa|leak\w*|putkirik\w*|sähkövi\w*|power outage|electrician"
                r"|sähkömie\w*)\b", re.I),
     "Emergency plumbing or electrical repairs are not offered. Recommend closing and referring the customer "
     "to an emergency repair service."),
    (re.compile(r"(lvi-suunnittelu\w*|suunnittelu\w*[^.]{0,60}uu\w* (?:\w+ )?(?:rakennu\w*|toimisto\w*)"
                r"|uudisrakennu\w*[^.]{0,60}suunnittelu\w*|design of (?:a )?new|new[- ]build\w*[^.]{0,30}design)", re.I),
     "Design of new buildings is not offered. Recommend closing with a referral to a design office."),
    (re.compile(r"\b(siivou\w*|cleaning services?|window cleaning|ikkunanpesu\w*)\b", re.I),
     "Cleaning services other than ventilation ducts are not offered."),
    (re.compile(r"\b(Sweden|Ruotsi\w*|Estonia|Viro\w*|Tallinn\w*|Stockholm\w*|Norway|Norja\w*)\b", re.I),
     "Work outside Finland is not offered."),
]

CITIES = {  # stem -> (city, region)
    "helsin": ("Helsinki", "Uusimaa"), "espoo": ("Espoo", "Uusimaa"), "vantaa": ("Vantaa", "Uusimaa"),
    "kauniai": ("Kauniainen", "Uusimaa"), "kerava": ("Kerava", "Uusimaa"), "järvenpää": ("Järvenpää", "Uusimaa"),
    "porvoo": ("Porvoo", "Uusimaa"), "lohja": ("Lohja", "Uusimaa"), "kirkkonum": ("Kirkkonummi", "Uusimaa"),
    "sipoo": ("Sipoo", "Uusimaa"), "hyvinkää": ("Hyvinkää", "Uusimaa"), "tuusula": ("Tuusula", "Uusimaa"),
    "nurmijärv": ("Nurmijärvi", "Uusimaa"), "tampere": ("Tampere", "Pirkanmaa"), "tampereel": ("Tampere", "Pirkanmaa"),
    "nokia": ("Nokia", "Pirkanmaa"), "ylöjärv": ("Ylöjärvi", "Pirkanmaa"), "kangasala": ("Kangasala", "Pirkanmaa"),
    "lempäälä": ("Lempäälä", "Pirkanmaa"), "pirkkala": ("Pirkkala", "Pirkanmaa"),
    "valkeakosk": ("Valkeakoski", "Pirkanmaa"), "turku": ("Turku", "Varsinais-Suomi"),
    "turun": ("Turku", "Varsinais-Suomi"), "turus": ("Turku", "Varsinais-Suomi"),
    "hämeenlinn": ("Hämeenlinna", "Kanta-Häme"), "jyväskyl": ("Jyväskylä", "Keski-Suomi"),
    "lahti": ("Lahti", "Päijät-Häme"), "lahde": ("Lahti", "Päijät-Häme"), "oulu": ("Oulu", "Pohjois-Pohjanmaa"),
    "kuopio": ("Kuopio", "Pohjois-Savo"), "rovanie": ("Rovaniemi", "Lappi"), "kajaani": ("Kajaani", "Kainuu"),
}
OUTSIDE_AREA_REGIONS = {"Pohjois-Pohjanmaa", "Lappi", "Kainuu"}   # "southern and central Finland" only
MONTH_NUM = {m: i for i, m in enumerate(
    ["tammi", "helmi", "maalis", "huhti", "touko", "kesä", "heinä", "elo", "syys", "loka", "marras", "joulu"], 1)}
MONTH_NUM.update({m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
     "November", "December"], 1)})


def _number(text: str) -> Optional[float]:
    m = re.search(r"\d{1,3}(?:[  ,]\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?", text or "")
    if not m:
        return None
    raw = m.group(0).replace(" ", " ")
    if re.fullmatch(r"\d{1,3}(?:[ ,]\d{3})+", raw):
        return float(raw.replace(" ", "").replace(",", ""))
    return float(raw.replace(",", "."))


def _sentence(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    rights = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    right = min(rights) + 1 if rights else len(text)
    return " ".join(text[left:right].split())


def _docs(enquiry: Enquiry):
    # e-mails first (the customer's own words), then attachments
    return sorted(enquiry.documents, key=lambda d: 0 if d.kind == "email" else 1)


def _city(text: str) -> Optional[tuple[str, str]]:
    low = (text or "").lower()
    hits = [(low.find(stem), v) for stem, v in CITIES.items() if stem in low]
    return min(hits)[1] if hits else None


class ArvotecDomain(Domain):
    name = "arvotec"
    label_aliases = LABEL_ALIASES

    # --- matching ---------------------------------------------------------------------------------
    def match_services(self, enquiry: Enquiry, catalogue: list[CatalogueService]) -> list[ServiceSuggestion]:
        texts = [enquiry.subject] + [d.text for d in enquiry.documents if d.kind == "email"]
        sentences = [s for t in texts for s in SENTENCE_SPLIT.split(t or "") if s.strip()]
        by_id = {s.service_id: s for s in catalogue}
        out = []
        for sid, pats in SERVICE_KEYWORDS.items():
            if sid not in by_id:
                continue
            hits, evidence = [], ""
            for sent in sentences:
                if PAST.search(sent):
                    continue   # "kuntotutkimus on tehty 2019" describes the past, not a request
                for p in pats:
                    m = re.search(p, sent, re.I)
                    if m:
                        hits.append(m.group(0).strip())
                        evidence = evidence or " ".join(sent.split())
            if hits:
                svc = by_id[sid]
                price = f" Indicative price: {svc.indicative_price}." if svc.indicative_price else ""
                out.append(ServiceSuggestion(
                    service_id=sid, service_name=svc.name, score=float(len(set(hits))), evidence=evidence,
                    reason=f"Customer mentions \"{', '.join(dict.fromkeys(hits))}\".{price}"))
        return sorted(out, key=lambda s: s.score, reverse=True)

    # --- extraction ---------------------------------------------------------------------------------
    def extract_facts(self, enquiry: Enquiry, customer: Customer) -> list[ExtractedFact]:
        docs = _docs(enquiry)
        facts: dict[str, ExtractedFact] = {}

        def put(key, value, evidence):
            if key not in facts and value and str(value).strip():
                facts[key] = ExtractedFact(key=key, value=str(value).strip(" .,:;"), evidence=evidence)

        # floor area: "C12 ja C14, kumpikin 58 m²" -> 2 x 58 m2
        for d in docs:
            m = re.search(rf"\b([A-Z]\d{{1,3}})\s+(?:ja|and)\s+([A-Z]\d{{1,3}}),?\s*(?:kumpikin|molemmat|each)\s*{NUM}{M2}",
                          d.text)
            if m:
                each = _number(m.group(3))
                put("floor_area_m2", f"{2 * each:g} m² (2 × {each:g} m², apartments {m.group(1)} and {m.group(2)})",
                    _sentence(d.text, m.start(), m.end()))
                break
        for d in docs:
            for m in re.finditer(rf"{NUM}{M2}", d.text):
                before = d.text[max(0, m.start() - 40):m.start()].lower()
                if re.search(r"roof|katto|katon|kato", before):
                    continue
                put("floor_area_m2", f"{_number(m.group(1)):g} m²", _sentence(d.text, m.start(), m.end()))
                break
            if "floor_area_m2" in facts:
                break

        for key, pats in PATTERNS.items():
            if key in facts:
                continue
            for d in docs:
                for pat in pats:
                    m = re.search(pat, d.text, re.I | re.M)
                    if m:
                        if key == "earlier_surveys":   # "kuntotutkimus" + "2019"
                            value = " ".join(g for g in m.groups() if g)
                        else:
                            value = m.group(1) if m.groups() else m.group(0)
                        if key in {"structural_openings_permission", "samples_allowed"}:
                            value = f"Yes ({m.group(0).strip()})"
                        put(key, value, _sentence(d.text, m.start(), m.end()))
                        break
                if key in facts:
                    break

        # equipment list provided as an attachment / section
        for d in docs:
            m = re.search(r"(equipment list|laiteluettelo|laitelista)", d.text, re.I)
            if m:
                put("equipment_list", f"Provided in {d.name}", _sentence(d.text, m.start(), m.end()))
                break

        # 12-month consumption table in a spreadsheet attachment
        for d in docs:
            if "[sheet:" not in d.text:
                continue
            lines = [ln for ln in d.text.splitlines() if "|" in ln]
            header = next((ln for ln in lines if re.search(r"MWh|kWh|m3|m³", ln)), None)
            rows = [ln.split(" | ") for ln in lines if re.match(r"\d{4}-\d{2}\s*\|", ln)]
            if header and len(rows) >= 12:
                cols = [c.strip() for c in header.split(" | ")]
                sums = {}
                for i, col in enumerate(cols[1:], 1):
                    try:
                        sums[col] = sum(float(r[i]) for r in rows)
                    except (ValueError, IndexError):
                        pass
                summary = ", ".join(f"{c} {v:,.1f}".replace(",", " ") for c, v in sums.items())
                put("energy_consumption_12m", f"{len(rows)} months ({rows[0][0].strip()} – {rows[-1][0].strip()}): {summary}",
                    header)
                elec = next((v for c, v in sums.items() if re.search(r"sähkö|electric", c, re.I) and "MWh" in c), None)
                if elec is not None:
                    put("annual_electricity", f"≈ {elec:,.0f} MWh/year (sum of the 12-month table)".replace(",", " "),
                        header)
        return list(facts.values())

    def derive_facts(self, facts: list[ExtractedFact], enquiry: Enquiry, customer: Customer) -> list[ExtractedFact]:
        by_key = {f.key: f for f in facts}
        out = list(facts)

        def add(key, value, evidence):
            if key not in by_key:
                f = ExtractedFact(key=key, value=value, evidence=evidence, source="derived")
                by_key[key] = f
                out.append(f)

        if "floor_area_m2" in by_key:   # S-VD accepts "apartments/rooms or m²"
            add("size_apartments_or_m2", by_key["floor_area_m2"].value, f"From floor area: {by_key['floor_area_m2'].value}")
        roof = by_key.get("roof_area_and_type")
        if roof and re.search(r"flat|tasa", roof.value, re.I):
            add("roof_orientation", "Flat roof: panel orientation can be chosen freely",
                f"From roof type: {roof.value}")
        if customer.is_placeholder and enquiry.sender:
            add("customer_details", f"{enquiry.sender} (from the e-mail; not yet in the customer list)",
                "E-mail sender")
        return out

    # --- questions --------------------------------------------------------------------------------
    def question_for(self, key: str, catalogue: list[CatalogueService]) -> tuple[str, str | None]:
        if key in QUESTIONS:
            return QUESTIONS[key]
        label = next((s.required_info_labels.get(key) for s in catalogue if key in s.required_info_labels), None)
        return f"Could you tell us the {label or key.replace('_', ' ')}?", None

    def base_keys(self, customer: Customer) -> list[str]:
        return ["customer_details"] if customer.is_placeholder else []

    def language(self, text: str) -> str:
        fi = len(re.findall(r"\b(hei|moi|ja|on|olisi|tarvitsisimme|terveisin|että|kiitos|haluaisimme|voitteko)\b", text, re.I))
        return "fi" if fi >= 2 or len(re.findall(r"[äöå]", text, re.I)) >= 5 else "en"

    # --- business rules ----------------------------------------------------------------------------
    def rules(self, enquiry: Enquiry, customer: Customer, analysis: EnquiryAnalysis,
              selected_service_ids: list[str], catalogue: list[CatalogueService]) -> list[Flag]:
        flags: list[Flag] = []
        emails = " ".join([enquiry.subject] + [d.text for d in enquiry.documents if d.kind == "email"])
        alltext = " ".join([enquiry.subject] + [d.text for d in enquiry.documents])
        facts = {f.key: f.value for f in analysis.facts}

        spam_hits = set(h.lower() for h in SPAM.findall(emails))
        if len(spam_hits) >= 2 and not analysis.suggestions:
            flags.append(Flag(kind="spam", severity="blocker",
                              message="Looks like unsolicited marketing (spam), not a customer enquiry. "
                                      "Close it without a reply."))
            return flags

        if URGENT.search(emails):
            flags.append(Flag(kind="urgent", severity="warning",
                              message="The customer says this is urgent. Reply today, even if the answer is "
                                      "that the request is outside our services."))
        elif SOON.search(emails):
            flags.append(Flag(kind="urgent", severity="info", message="The customer asks for a quick start."))

        for pattern, message in NOT_OFFERED:
            if pattern.search(emails):
                flags.append(Flag(kind="not_offered", severity="warning", message=message))

        if customer.is_placeholder:
            flags.append(Flag(kind="new_customer", severity="warning",
                              message="The sender is not in the customer list. Create the customer in the CRM "
                                      "and confirm their details before quoting."))
        else:
            sender_domain = (re.search(r"@([\w.\-]+)", enquiry.sender or "") or [None, None])[1]
            if sender_domain and customer.email_domain and sender_domain.lower() != customer.email_domain:
                flags.append(Flag(kind="sender_mismatch", severity="info",
                                  message=f"The sender ({sender_domain}) differs from the customer's main contact "
                                          f"domain ({customer.email_domain}). Check that the right customer is selected."))

        place = _city(facts.get("address", "")) or _city(alltext) or _city(customer.city or "")
        if place and place[1] in OUTSIDE_AREA_REGIONS:
            flags.append(Flag(kind="eligibility", severity="warning",
                              message=f"{place[0]} is outside Arvotec's service area (southern and central Finland)."))

        area = _number(facts.get("floor_area_m2", ""))
        year = _number(facts.get("year_built", ""))
        for sid in selected_service_ids:
            if sid == "S-EA" and area is not None:
                ok = area >= 1000
                flags.append(Flag(kind="eligibility", service_id=sid, severity="info" if ok else "blocker",
                                  message=(f"Energy audit: {area:g} m² meets the 1,000 m² minimum." if ok else
                                           f"Energy audit needs at least 1,000 m²; this building is {area:g} m².")))
            if sid == "S-AS" and year is not None:
                flags.append(Flag(kind="eligibility", service_id=sid, severity="info",
                                  message=(f"Hazardous-materials survey is mandatory: built {year:.0f} (before 1994) "
                                           f"and a renovation is planned." if year < 1994 else
                                           f"Built {year:.0f} (1994 or later): the survey is optional.")))
            if sid == "S-TH":
                timing = facts.get("preferred_timing", "")
                month = next((n for k, n in MONTH_NUM.items() if k in timing.lower()), None)
                if month is None:
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="info",
                                      message="Thermal imaging needs a 15 °C indoor–outdoor difference: book it "
                                              "between November and March."))
                else:
                    ok = month in (11, 12, 1, 2, 3)
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="info" if ok else "blocker",
                                      message=("Preferred timing is within the Nov–Mar thermal imaging season." if ok
                                               else "Preferred timing is outside the Nov–Mar season; propose a winter date.")))
            if sid == "S-VD":
                vt = facts.get("ventilation_type", "")
                if re.search(r"painovoim|natural", vt, re.I):
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="blocker",
                                      message="Duct cleaning and balancing needs mechanical ventilation; this building "
                                              "has natural ventilation."))
                elif vt:
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="info",
                                      message=f"Mechanical ventilation confirmed ({vt})."))
            if sid == "S-PV":
                roof = _number(facts.get("roof_area_and_type", ""))
                if roof is not None:
                    ok = roof >= 100
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="info" if ok else "blocker",
                                      message=(f"Roof {roof:g} m² meets the 100 m² minimum for a PV study." if ok else
                                               f"PV study needs a roof of at least 100 m²; this roof is {roof:g} m².")))
            if sid == "S-HM":
                if place is None:
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="warning",
                                      message="HVAC maintenance is only available in Uusimaa and Pirkanmaa: "
                                              "confirm the site location."))
                elif place[1] in ("Uusimaa", "Pirkanmaa"):
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="info",
                                      message=f"HVAC maintenance is available in {place[0]} ({place[1]})."))
                else:
                    flags.append(Flag(kind="eligibility", service_id=sid, severity="blocker",
                                      message=f"HVAC maintenance is only offered in Uusimaa and Pirkanmaa; the site is "
                                              f"in {place[0]} ({place[1]}). Remove this service or refer the customer."))
        return flags
