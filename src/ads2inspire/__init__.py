from pathlib import Path
import re
from time import sleep
import urllib.request
import bibtexparser
from bibtexparser.middlewares import NormalizeFieldKeys


def parse_aux(aux_path):
    """Read a .aux file, parse for paths to bib files, referenced keys

    Parameters
    ----------
    aux_path: `PathLike`
      Path to .aux file

    Returns
    -------
    aux: string
      Contents of the aux file

    bib_path_strs: array of string
      An array of strings which are the paths of .bib files which were
      referenced in the aux file

    cite_keys: array of string
      An array of keys which were referenced in the aux file
    """

    aux_path = Path(aux_path)

    with aux_path.open("r") as aux_file:
        aux = aux_file.read()

    # Find out which .bib files were used
    try:
        bib_path_strs = re.search("\\\\bibdata\\{(.*?)\\}", aux).group(1).split(",")
    except:
        bib_path_strs = []

    # Filter out revtex's <job>Notes.bib files
    # This is kind of a hack... is there a better way?
    revtex_Notes_name = aux_path.stem + "Notes"
    bib_path_strs = [ path for path in bib_path_strs if path != revtex_Notes_name ]

    # And which citation keys were used
    cite_pat = re.compile("\\\\citation\\{(.*?)\\}")

    pos = 0
    cite_keys = []
    while True:
        match = cite_pat.search(aux, pos)
        if match is not None:
            more_keys = match.group(1).split(',')
            cite_keys.extend(more_keys)
            pos = match.span()[1]
        else:
            break

    return aux, bib_path_strs, list(set(cite_keys))


def load_bib_dbs(bib_path_strs):
    """Read a collection of .bib files using `bibtexparser`.

    Parameters
    ----------
    bib_path_strs: array of string
      An array of strings which are the paths of .bib files to attempt
      to open and parse

    Returns
    -------
    bib_paths: array of `PathLike`
      The Path objects for .bib files that were found and successfully
      parsed.

    bib_dbs: array of `bibtexparser.Library`
      The corresponding Library objects, see documentation for
      bibtexparser (v2) for details.
    """

    bib_paths = []
    bib_dbs = []
    for path_str in bib_path_strs:
        if Path(path_str).exists():
            path = path_str
        elif Path(path_str + ".bib").exists():
            path = path_str + ".bib"
        else:
            print(f"Neither {path_str} nor {path_str}.bib exist")
            continue

        try:
            # Lowercase field names (e.g. DOI -> doi), as bibtexparser v1 did
            bib_db = bibtexparser.parse_file(path, append_middleware=[NormalizeFieldKeys()])
        except Exception as e:
            print(f"{path} exists but parsing failed, error:")
            print(repr(e))
            continue

        bib_paths.append(path)
        bib_dbs.append(bib_db)

    return bib_paths, bib_dbs


def filter_ads_keys(cite_keys):
    """Select keys matching the pattern of ADS bibtex keys.

    The current pattern to match is: `"\d\d\d\d..............."`

    Parameters
    ----------
    cite_keys: array of string
      An array of bibtex keys

    Returns
    -------
    ads_keys: array of string
      The matching keys from cite_keys
    """

    ads_pat = re.compile("\d\d\d\d...............")
    return [key for key in cite_keys if ads_pat.match(key) is not None]


def filter_not_insp_keys(cite_keys):
    """Select keys that do not match the pattern of INSPIRE bibtex keys.

    The current pattern to /not/ match is: `".*?:\d\d\d\d[a-z]{2,3}"`

    Parameters
    ----------
    cite_keys: array of string
      An array of bibtex keys

    Returns
    -------
    not_insp_keys: array of string
      The non-matching keys from cite_keys
    """

    insp_pat = re.compile(".*?:\d\d\d\d[a-z]{2,3}")
    return [key for key in cite_keys if insp_pat.match(key) is None]

def missing_insp_keys(cite_keys, bib_dbs):
    """Select cite_keys that are INSPIRE keys but missing from bib_dbs.

    Parameters
    ----------
    cite_keys: array of string
      Bibtex keys to filter

    bib_dbs: array of `bibtexparser.Library`

    Returns
    -------
    missing_keys: array of string
      The keys from cite_keys which are INSPIRE keys but were not found in bib_dbs.
    """

    not_insp_keys = filter_not_insp_keys(cite_keys)
    insp_keys = set(cite_keys) - set(not_insp_keys)

    found_keys = set()

    for insp_key in insp_keys:
        for bib_db in bib_dbs:
            if insp_key in bib_db.entries_dict:
                found_keys.add(insp_key)

    missing_keys = insp_keys - found_keys

    return list(missing_keys)

def missing_key_dummy_mapping(missing_keys):
    """Create a dummy key_mapping for INSPIRE texkeys

    Parameters
    ----------
    missing_keys: array of string
      The keys from cite_keys which are INSPIRE keys but were not found in bib_dbs.

    Returns
    -------
    key_mapping: dict
      Each key in missing_keys will appear in key_mapping as
      key_mapping[key]['texkey'] = key
    """

    return { key: {'texkey': key} for key in missing_keys }

def filter_matchable_fields(cite_keys, bib_dbs, desired_fields=["eprint", "doi"]):
    """Select bibtex entries which have certain desired fields.

    To look up an entry in a different database, we need a
    well-known identifier like a DOI or arXiv identifier.  This
    function will select those entries which have enough info (by
    having desired fields) that we can search for them in another DB.
    The return is a mapping from bibkeys to their bib entries, where
    the entries have been stripped down to only the desired well-known
    identifiers.

    Parameters
    ----------
    cite_keys: array of string
      Bibtex keys to filter

    bib_dbs: array of `bibtexparser.Library`

    desired_fields: array of string, optional [default: `['eprint', 'doi']`]
      Fields whose presence lets us search in another DB.

    Returns
    -------
    key_mapping: dict
      For a key `ads_key`, the value is a dict which is a filtered bib
      entry.  This resulting dict has keys coming from
      `desired_fields`.  For example, you can access
      `key_mapping[ads_key]['doi']`.
    """

    key_mapping = {}
    for ads_key in cite_keys:
        for bib_db in bib_dbs:
            if ads_key in bib_db.entries_dict:
                entry = bib_db.entries_dict[ads_key]
                filtered_entry = {
                    field: val for field, val in entry.items() if field in desired_fields
                }
                if len(filtered_entry) > 0:
                    key_mapping[ads_key] = filtered_entry

    return key_mapping


def maybe_get_insp_bib(url, max_retries=3, sleep_ms=500):
    """Try to query an INSPIRE URL, with retries, and sleeping

    Parameters
    ----------
    url: string

    max_retries: int, optional [default: 3]

    sleep_ms: numeric, optional [default: 500]
      Length of sleep (in milliseconds) between HTTP 429 codes

    Returns
    -------
    response: bytes or None
      The positive response from INSPIRE; None if an error occurs, or
      if we failed the max number of times.
    """

    print(f"requesting {url}")
    n_retries = 0
    while n_retries < max_retries:
        try:
            req = urllib.request.urlopen(url)
        except urllib.error.HTTPError as e:
            print(e)
            if e.code == 429:
                retry_time = req.getheaders()["retry-in"]
                print(f'got 429 with "retry-in"={retry_time}')
                print(f"going to sleep for {sleep_ms}ms")
                sleep(sleep_ms / 1000.0)
                n_retries = n_retries + 1
                continue
            else:
                return None
        except urllib.error.URLError as e:
            print(e)
            return None
        else:  # Success
            return req.read()
    # maxed out on retries
    print(f"too many ({n_retries}) retries")
    return None


def maybe_get_insp_bib_methods(possible_keys, max_retries_per_key=3, sleep_ms=500):
    """Try to query INSPIRE using a dictionary of possible keys.

    Currently supported keys are 'doi', 'eprint', and 'texkey'.

    Parameters
    ----------
    possible_keys: dict
      Keys are one of 'doi', 'eprint', 'texkey'.

    max_retries_per_key: int, optional [default: 3]

    sleep_ms: numeric, optional [default: 500]
      Length of sleep (in milliseconds) between HTTP 429 codes

    Returns
    -------
     response: bytes or None
      The positive response from INSPIRE; None if an error occurs, or
      if we failed the max number of times.
    """

    insp_api_base = "https://inspirehep.net/api/"
    fetchers = {
        "doi": (lambda doi: insp_api_base + "doi/" + doi + "?format=bibtex"),
        "eprint": (lambda eprint: insp_api_base + "arxiv/" + eprint + "?format=bibtex"),
        "texkey": (lambda key: insp_api_base + "literature/?format=bibtex&q=texkey:" + key),
    }

    possible_urls = [fetchers[method](val) for method, val in possible_keys.items()]

    for url in possible_urls:
        bibdata = maybe_get_insp_bib(url, max_retries=max_retries_per_key, sleep_ms=sleep_ms)
        if bibdata is not None:
            return bibdata
        else:
            sleep(sleep_ms / 1000.0)

    # If we got here, failed to find an INSPIRE entry
    return None


def extract_key_from_bib_str(bibdata):
    """Extract the bib key from a single bib entry.

    Parameters
    ----------
    bibdata: string
      A string containing one bibliography entry, e.g. a string that
      starts like "@article{Stein:2019buj,\n".

    Returns
    -------
    key: string
    """

    match = re.match("@(.*?)\\{(.*?),", bibdata)
    if match is not None:
        return match.group(2)
    else:
        return None


def get_insp_replacements_query(key_mapping, max_retries_per_key=3, sleep_ms=500):
    """Query INSPIRE for replacement keys.

    Parameters
    ----------
    key_mapping: dict
      Same format as that returned by `filter_matchable_fields`:
      For a key `ads_key`, the value is a dict which is a filtered bib
      entry.  This resulting dict has keys coming from
      `desired_fields`.  For example, you can access
      `key_mapping[ads_key]['doi']`.

    max_retries_per_key: int, optional [default: 3]

    sleep_ms: numeric, optional [default: 500]
      Length of sleep (in milliseconds) between HTTP 429 codes

    Returns
    -------
    replacements: array of dict
      Each dict has keys "ads_key", "insp_key", and "bib_str".
    """

    replacements = []

    for ads_key, possible_keys in key_mapping.items():
        bibdata = maybe_get_insp_bib_methods(possible_keys,
                                             max_retries_per_key=max_retries_per_key,
                                             sleep_ms=sleep_ms)
        if bibdata is None:
            print(f"No bib entries found for ads_key={ads_key}")
        else:
            bib_str = bibdata.decode("utf-8")
            insp_key = extract_key_from_bib_str(bib_str)
            rep_data = {"ads_key": ads_key, "insp_key": insp_key, "bib_str": bib_str}
            replacements.append(rep_data)

    return replacements


def find_already_present_insp_keys(replacements, bib_dbs):
    """Filter replacements to those whose INSPIRE key appear in bibs.

    Parameters
    ----------
    replacements: array of dict
      Each dict has keys "ads_key", "insp_key", and "bib_str".

    bib_dbs: array of `bibtexparser.Library`

    Returns
    -------
    already_present_insp_keys: set of string
      Strings are INSPIRE keys appearing in `bib_dbs`
    """

    already_present_insp_keys = []
    for rep in replacements:
        for bib_db in bib_dbs:
            if rep["insp_key"] in bib_db.entries_dict:
                already_present_insp_keys.append(rep["insp_key"])

    return set(already_present_insp_keys)


# Any macro with "cite" in its name (\cite, \citep, \Citet*, \parencite,
# \textcite, \nocite, \cites, ...), followed by any mix of [...]
# optional arguments and {...} key groups.
CITE_CMD_PAT = re.compile(
    r"\\(?P<name>[a-zA-Z]*[cC]ite[a-zA-Z]*)\*?"
    r"(?P<args>(?:\s*(?:\[[^\]]*\]|\{[^{}]*\}))+)"
)
CITE_ARG_PAT = re.compile(r"\[[^\]]*\]|\{([^{}]*)\}")
# A key is a run of characters that aren't commas, whitespace, or %.
CITE_KEY_PAT = re.compile(r"[^,\s%]+")


def replace_cite_keys(tex, mapping):
    """Replace citation keys inside citation commands only.

    Only whole keys inside the {...} arguments of citation commands are
    replaced; all surrounding whitespace and line breaks are preserved.
    Keys inside %-comments within a citation are also replaced.

    Parameters
    ----------
    tex: string
      Contents of a tex file

    mapping: dict
      Maps old keys to new keys

    Returns
    -------
    tex: string
      The rewritten tex
    """

    def fix_keys(body):
        return CITE_KEY_PAT.sub(lambda k: mapping.get(k.group(0), k.group(0)), body)

    def fix_arg(arg):
        if arg.group(1) is None:  # an optional [...] argument
            return arg.group(0)
        return "{" + fix_keys(arg.group(1)) + "}"

    def fix_cmd(cmd):
        if cmd.group("name") == "citetext":  # natbib: free text, not keys
            return cmd.group(0)
        prefix = cmd.group(0)[: cmd.start("args") - cmd.start()]
        return prefix + CITE_ARG_PAT.sub(fix_arg, cmd.group("args"))

    return CITE_CMD_PAT.sub(fix_cmd, tex)


def rewrite_tex_file(texpath, replacements, backup=False):
    """Rewrite a tex file, replacing ADS keys with INSPIRE keys.

    Parameters
    ----------
    texpath: PathLike
      Path to tex file to rewrite

    replacements: array of dict
      Each dict has keys "ads_key", "insp_key", and "bib_str".

    backup: bool, optional [default: False]
      If True, first back up the tex file (using suffix ".bak.tex")
    """

    texpath = Path(texpath)

    with texpath.open("r") as texfile:
        tex = texfile.read()

    if backup:
        with texpath.with_suffix(".bak.tex").open("w") as backupfile:
            backupfile.write(tex)

    mapping = {rep["ads_key"]: rep["insp_key"] for rep in replacements}
    tex = replace_cite_keys(tex, mapping)

    with texpath.open("w") as texfile:
        texfile.write(tex)


def append_needed_to_bib_file(bibpath, replacements, bib_dbs, backup=False):
    """Append needed INSPIRE bib entried to bib file.

    Filters `replacements` down, using `bib_dbs`, to just those which
    are missing; then appends their bib entries to the bib file.

    Parameters
    ----------
    bibpath: PathLike
      Path to bib file to append

    replacements: array of dict
      Dicts mapping ADS keys to INSPIRE keys, with bib entries.
      Each dict has keys "ads_key", "insp_key", and "bib_str".

    bib_dbs: array of `bibtexparser.Library`

    backup: bool, optional [default: False]
      If True, first back up the bib file (using suffix ".bak.bib")

    """

    bibpath = Path(bibpath)

    all_fetched_insp_keys = {rep["insp_key"] for rep in replacements}
    already_present_insp_keys = find_already_present_insp_keys(replacements, bib_dbs)
    need_to_write_insp_keys = all_fetched_insp_keys - already_present_insp_keys

    if len(need_to_write_insp_keys) == 0:
        return

    if bibpath.exists():
        pass
    elif bibpath.with_suffix(".bib").exists():
        bibpath = bibpath.with_suffix(".bib")
    else:
        print(f"Neither {bibpath} nor {bibpath}.bib exists")
        raise FileExistsError

    with bibpath.open("r") as bibfile:
        bib = bibfile.read()

    if backup:
        with bibpath.with_suffix(".bak.bib").open("w") as backupfile:
            backupfile.write(bib)

    breaker = "%" * 60 + "\n"
    bib = bib + "\n" + breaker + breaker + "\n"

    for rep in replacements:
        if rep["insp_key"] in need_to_write_insp_keys:
            bib = bib + rep["bib_str"] + "\n"

    with bibpath.open("w") as bibfile:
        bibfile.write(bib)


def find_bib_entry_spans(bib, key):
    """Find the text spans of all bib entries with a given key.

    Parameters
    ----------
    bib: string
      Contents of a bib file

    key: string
      The citation key to look for (matched case-insensitively, as
      BibTeX does)

    Returns
    -------
    spans: array of (int, int)
      Each tuple is (start, end) such that `bib[start:end]` is the whole
      entry, from the "@" through the closing brace or parenthesis.
    """

    entry_pat = re.compile(
        r"@\s*[a-zA-Z]+\s*([{(])\s*" + re.escape(key) + r"\s*,", re.IGNORECASE
    )

    spans = []
    for match in entry_pat.finditer(bib):
        closer = "}" if match.group(1) == "{" else ")"
        depth = 0  # brace depth inside the entry
        end = None
        for i in range(match.end(), len(bib)):
            c = bib[i]
            if c == "{":
                depth += 1
            elif c == "}":
                if depth == 0 and closer == "}":
                    end = i + 1
                    break
                depth -= 1
            elif c == ")" and depth == 0 and closer == ")":
                end = i + 1
                break
        if end is None:
            print(f"Could not find the end of the bib entry for {key}; leaving it alone")
            continue
        spans.append((match.start(), end))

    return spans


def replace_entries_in_bib_files(bib_paths, replacements, bib_dbs, backup=False):
    """Replace old bib entries in place with their INSPIRE entries.

    Each old entry (found by its "ads_key") is replaced, in whichever
    bib file contains it, by the INSPIRE entry.  If the INSPIRE entry
    is already present in some bib file, or was already inserted for
    another old key, the old entry is deleted instead.  INSPIRE entries
    that do not replace any old entry (e.g. from `--fill-missing`) are
    appended to the first bib file.  Text outside of the replaced
    entries is left untouched.

    Parameters
    ----------
    bib_paths: array of PathLike
      Paths to the bib files, as returned by `load_bib_dbs`

    replacements: array of dict
      Dicts mapping ADS keys to INSPIRE keys, with bib entries.
      Each dict has keys "ads_key", "insp_key", and "bib_str".

    bib_dbs: array of `bibtexparser.bibdatabase.BibDatabase`
      The parsed contents of `bib_paths`, in the same order

    backup: bool, optional [default: False]
      If True, first back up each bib file that is changed (using
      suffix ".bak.bib")
    """

    already_present_insp_keys = find_already_present_insp_keys(replacements, bib_dbs)
    inserted_insp_keys = set()

    new_bibs = []
    for bibpath, bib_db in zip(bib_paths, bib_dbs):
        bibpath = Path(bibpath)
        with bibpath.open("r") as bibfile:
            bib = bibfile.read()

        edits = []  # (start, end, new_text)
        for rep in replacements:
            if rep["ads_key"] == rep["insp_key"]:
                continue
            if rep["ads_key"] not in bib_db.entries_dict:
                continue
            for start, end in find_bib_entry_spans(bib, rep["ads_key"]):
                insp_key = rep["insp_key"]
                if insp_key in already_present_insp_keys or insp_key in inserted_insp_keys:
                    # Delete the old entry, along with its trailing newline
                    if bib.startswith("\n", end):
                        end += 1
                    edits.append((start, end, ""))
                else:
                    edits.append((start, end, rep["bib_str"].strip()))
                    inserted_insp_keys.add(insp_key)

        # Apply from the end of the file backwards so earlier offsets stay valid
        new_bib = bib
        for start, end, new_text in sorted(edits, reverse=True):
            new_bib = new_bib[:start] + new_text + new_bib[end:]

        new_bibs.append((bibpath, bib, new_bib))

    # Anything not yet in a bib file gets appended to the first one
    to_append = []
    for rep in replacements:
        insp_key = rep["insp_key"]
        if insp_key not in already_present_insp_keys and insp_key not in inserted_insp_keys:
            to_append.append(rep["bib_str"])
            inserted_insp_keys.add(insp_key)

    if to_append and new_bibs:
        bibpath, bib, new_bib = new_bibs[0]
        breaker = "%" * 60 + "\n"
        new_bib = new_bib + "\n" + breaker + breaker + "\n"
        for bib_str in to_append:
            new_bib = new_bib + bib_str + "\n"
        new_bibs[0] = (bibpath, bib, new_bib)

    for bibpath, bib, new_bib in new_bibs:
        if new_bib == bib:
            continue
        print(f"rewriting {bibpath}, backup={backup}")
        if backup:
            with bibpath.with_suffix(".bak.bib").open("w") as backupfile:
                backupfile.write(bib)
        with bibpath.open("w") as bibfile:
            bibfile.write(new_bib)
