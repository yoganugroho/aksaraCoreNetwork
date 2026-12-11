// The scholarly tags of an article page, from src/lib/article-meta.ts
// (SPEC-publishing R7; task PB7; criterion 6). Run with: pnpm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { citationTags, dublinCoreTags, jsonLd, primaryText, safeJsonLd } from '../src/lib/article-meta.ts';

// Two authors with two affiliations each, two languages and a DOI.
const article = {
  id: 'a1',
  status: 'PUBLISHED',
  journal: {
    short_name: 'eco',
    name: 'Journal of Ecology',
    issn_print: '1234-5678',
    issn_online: '2345-6789',
    publisher: 'Ecology Society',
  },
  issue: { id: 'i1', volume: 12, number: '3', year: 2026, title: null, cover_date: null, published_at: '2026-11-18T09:00:00Z' },
  texts: [
    { language: 'en', title: 'Soil carbon under cover crops', abstract: 'We measured soil carbon.', keywords: ['soil', 'carbon'], machine_translated: false },
    { language: 'id', title: 'Karbon tanah', abstract: 'Kami mengukur.', keywords: ['tanah'], machine_translated: true },
  ],
  contributors: [
    {
      display_name: 'Ada Lovelace',
      given_name: 'Ada',
      family_name: 'Lovelace',
      orcid: 'https://orcid.org/0000-0002-1825-0097',
      orcid_verified: true,
      is_corresponding: true,
      credit_roles: [],
      affiliations: [
        { name: 'University of Somewhere', ror: 'https://ror.org/02mhbdp94' },
        { name: 'Field Station North', ror: null },
      ],
    },
    {
      display_name: 'Grace Hopper',
      given_name: null,
      family_name: null,
      orcid: null,
      orcid_verified: false,
      is_corresponding: false,
      credit_roles: [],
      affiliations: [
        { name: 'Naval College', ror: null },
        { name: 'Yale University', ror: 'https://ror.org/03v76x132' },
      ],
    },
  ],
  references: [],
  article_type: 'Research article',
  license_url: 'https://creativecommons.org/licenses/by/4.0/',
  doi: '10.1234/eco.2026.7',
  doi_url: 'https://doi.org/10.1234/eco.2026.7',
  first_page: '101',
  last_page: '118',
  article_number: null,
  published_at: '2026-11-18T09:00:00Z',
  updated_at: '2026-11-18T09:00:00Z',
  url: 'https://aksara.example/j/eco/articles/a1',
  pdf_url: 'https://aksara.example/j/eco/articles/a1/pdf',
};

const values = (tags, name) => tags.filter(([n]) => n === name).map(([, v]) => v);

test('the primary-language text is the title, falling back to the first', () => {
  assert.equal(primaryText(article, 'en').title, 'Soil carbon under cover crops');
  assert.equal(primaryText(article, 'id').title, 'Karbon tanah');
  assert.equal(primaryText(article, 'fr').title, 'Soil carbon under cover crops');
});

test('citation tags: every one Google Scholar reads', () => {
  const tags = citationTags(article, 'en');
  const one = (name) => {
    const v = values(tags, name);
    assert.equal(v.length, 1, name);
    return v[0];
  };
  assert.equal(one('citation_title'), 'Soil carbon under cover crops');
  assert.equal(one('citation_publication_date'), '2026/11/18');
  assert.equal(one('citation_journal_title'), 'Journal of Ecology');
  assert.deepEqual(values(tags, 'citation_issn'), ['1234-5678', '2345-6789']);
  assert.equal(one('citation_publisher'), 'Ecology Society');
  assert.equal(one('citation_volume'), '12');
  assert.equal(one('citation_issue'), '3');
  assert.equal(one('citation_firstpage'), '101');
  assert.equal(one('citation_lastpage'), '118');
  assert.equal(one('citation_doi'), '10.1234/eco.2026.7');
  assert.equal(one('citation_pdf_url'), 'https://aksara.example/j/eco/articles/a1/pdf');
  assert.equal(one('citation_abstract_html_url'), 'https://aksara.example/j/eco/articles/a1');
  assert.equal(one('citation_language'), 'en');
  assert.equal(one('citation_keywords'), 'soil; carbon');
});

test('each author is followed by their institutions and ORCID iD, in order', () => {
  const names = ['citation_author', 'citation_author_institution', 'citation_author_orcid'];
  const authorTags = citationTags(article, 'en').filter(([n]) => names.includes(n));
  assert.deepEqual(authorTags, [
    ['citation_author', 'Lovelace, Ada'],
    ['citation_author_institution', 'University of Somewhere'],
    ['citation_author_institution', 'Field Station North'],
    ['citation_author_orcid', 'https://orcid.org/0000-0002-1825-0097'],
    ['citation_author', 'Grace Hopper'],
    ['citation_author_institution', 'Naval College'],
    ['citation_author_institution', 'Yale University'],
  ]);
});

test('an article number instead of pages; no empty tags', () => {
  const tags = citationTags({ ...article, first_page: null, last_page: null, article_number: 'e42', doi: null }, 'en');
  assert.deepEqual(values(tags, 'citation_firstpage'), ['e42']);
  assert.deepEqual(values(tags, 'citation_lastpage'), []);
  assert.deepEqual(values(tags, 'citation_doi'), []);
  assert.ok(tags.every(([, v]) => typeof v === 'string' && v.trim() !== ''));
});

test('Dublin Core', () => {
  const tags = dublinCoreTags(article, 'en');
  assert.deepEqual(values(tags, 'DC.title'), ['Soil carbon under cover crops']);
  assert.deepEqual(values(tags, 'DC.creator'), ['Lovelace, Ada', 'Grace Hopper']);
  assert.deepEqual(values(tags, 'DC.date'), ['2026-11-18']);
  assert.deepEqual(values(tags, 'DC.identifier'), ['https://doi.org/10.1234/eco.2026.7']);
  assert.deepEqual(values(tags, 'DC.rights'), ['https://creativecommons.org/licenses/by/4.0/']);
  assert.deepEqual(values(tags, 'DC.source'), ['Journal of Ecology']);
  assert.deepEqual(values(tags, 'DC.language'), ['en']);
  assert.deepEqual(values(tags, 'DC.subject'), ['soil', 'carbon']);
});

test('Schema.org ScholarlyArticle JSON-LD', () => {
  const ld = jsonLd(article, 'en');
  assert.equal(ld['@context'], 'https://schema.org');
  assert.equal(ld['@type'], 'ScholarlyArticle');
  assert.equal(ld.headline, 'Soil carbon under cover crops');
  assert.equal(ld.datePublished, '2026-11-18');
  assert.equal(ld.sameAs, 'https://doi.org/10.1234/eco.2026.7');
  assert.equal(ld.pageStart, '101');
  assert.equal(ld.pageEnd, '118');
  assert.equal(ld.license, 'https://creativecommons.org/licenses/by/4.0/');
  assert.equal(ld.author.length, 2);
  assert.deepEqual(ld.author[0], {
    '@type': 'Person',
    name: 'Ada Lovelace',
    givenName: 'Ada',
    familyName: 'Lovelace',
    identifier: 'https://orcid.org/0000-0002-1825-0097',
    affiliation: [
      { '@type': 'Organization', name: 'University of Somewhere', sameAs: 'https://ror.org/02mhbdp94' },
      { '@type': 'Organization', name: 'Field Station North' },
    ],
  });
  const periodical = ld.isPartOf.isPartOf.isPartOf;
  assert.equal(ld.isPartOf['@type'], 'PublicationIssue');
  assert.equal(ld.isPartOf.issueNumber, '3');
  assert.equal(ld.isPartOf.isPartOf.volumeNumber, '12');
  assert.deepEqual(periodical, {
    '@type': 'Periodical',
    name: 'Journal of Ecology',
    issn: ['1234-5678', '2345-6789'],
    publisher: { '@type': 'Organization', name: 'Ecology Society' },
  });
  assert.deepEqual(ld.encoding, { '@type': 'MediaObject', contentUrl: article.pdf_url, encodingFormat: 'application/pdf' });
});

test('JSON-LD is safe inside a script tag', () => {
  const text = safeJsonLd({ headline: '</script><script>alert(1)</script>' });
  assert.ok(!text.includes('</script>'));
  assert.ok(text.includes('\\u003c/script'));
  assert.equal(JSON.parse(text).headline, '</script><script>alert(1)</script>');
});
