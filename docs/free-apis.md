# Free lead-gen APIs

Find leads can use the 15 services below. Each one is off until its key is set, and stops at a cap that matches its free allowance. When one runs out or fails, the next one takes over.

Allowances were checked on the providers' own pages in December 2026, unless a note says otherwise.

## Services

| Service | Used for | Free allowance (= default cap) | Resets | Secret name |
|---|---|---|---|---|
| [Google Places](https://developers.google.com/maps/billing-and-pricing/pricing) | Find businesses (first choice) | 1,000 searches, up to 20 businesses each | Monthly | `GOOGLE_MAPS_API_KEY` |
| [Geoapify](https://www.geoapify.com/pricing/) | Find businesses | 3,000 credits | Daily | `GEOAPIFY_API_KEY` |
| [Foursquare](https://foursquare.com/pricing/) | Find businesses | 500 searches ([read this first](#before-you-sign-up)) | Monthly, not confirmed | `FOURSQUARE_API_KEY` |
| [Apify](https://apify.com/pricing) | Find businesses when Google Places can't answer | $5, about 1,000 businesses | Monthly | `APIFY_API_TOKEN` |
| [Exa](https://exa.ai/pricing) | Find the owner's name | $10, about 2,500 searches | Monthly | `EXA_API_KEY` |
| [Tavily](https://docs.tavily.com/documentation/api-credits) | Find the owner's name | 1,000 searches | Monthly | `TAVILY_API_KEY` |
| [Brave Search](https://api-dashboard.search.brave.com/documentation/pricing) | Find the owner's name | $5, about 1,000 searches | Monthly | `BRAVE_API_KEY` |
| [SerpApi](https://serpapi.com/pricing) | Find the owner's name | 250 searches | Monthly | `SERPAPI_API_KEY` |
| [Serper](https://serper.dev/) | Find the owner's name | 2,500 searches | Never (one-time) | `SERPER_API_KEY` |
| [Firecrawl](https://docs.firecrawl.dev/billing) | Read websites that need JavaScript | 1,000 pages | Monthly | `FIRECRAWL_API_KEY` |
| [Hunter](https://hunter.io/pricing) | Find the owner's email | 50 credits | Monthly | `HUNTER_API_KEY` |
| [Tomba](https://tomba.io/pricing) | Find the owner's email | 25 searches | Every 30 days | `TOMBA_API_KEY`, `TOMBA_API_SECRET` |
| [Treg](https://treg.to/llms.txt) | Find and check the owner's email | $1, at least 200 lookups | Never (one-time) | `TREG_API_KEY` |
| [Verifalia](https://verifalia.com/pricing) | Check an email | 25 checks | Daily | `VERIFALIA_USERNAME`, `VERIFALIA_PASSWORD` |
| [ZeroBounce](https://www.zerobounce.net/email-validation-pricing) | Check an email | 100 checks | Monthly | `ZEROBOUNCE_API_KEY` |

## Add a key

1. Sign up through the link in the table and copy the API key.
2. From the project folder, run this with the secret name from the table, and paste the key when asked:

   ```sh
   npx wrangler secret put EXA_API_KEY
   ```

3. Run Find leads. No deploy is needed.

Tomba and Verifalia need both of their secrets. For Verifalia, create a separate user with permission to submit and read email validations, instead of using the account login.

Never commit a key. For local development, put keys in `.dev.vars`, which git ignores.

## What happens in a run

1. **Find businesses:** Google Places, then Geoapify, then Foursquare, until the campaign's maximum is reached. Google results are shared out across the campaign's cities, and companies with over 1,000 reviews are used only when there aren't enough smaller ones. Businesses already found are not added twice. Apify runs only if Google Places could not answer, because it reads the same listings.
2. **Read the website:** our own reader goes first. Firecrawl runs only when a page is broken or needs JavaScript, never when a site blocks bots or its `robots.txt` says no.
3. **Qualify:** the lead is scored against the ICP.
4. **Find the owner:** one web search per lead, using the first search service with allowance left. A person is kept only when the result names both this company and an owner-level title.
5. **Find the email:** the owner's name goes to PDL, Hunter, Tomba, Apollo, Snov and Treg in that order, stopping at the first email found.
6. **Check the email:** Verifalia, MillionVerifier, ZeroBounce, Treg, then My-Addr. When one is out of credits, too slow (15 seconds) or can't decide, the next one is asked. A "valid" or "accepts all mail" result is reused for 30 days. Emails nobody could decide are tried again the next day.

Steps 4 to 6 skip leads that scored below the qualifying mark or whose website could not be read (the campaign page lists those for a manual look), so allowances go to leads worth contacting. Running enrichment by hand on a lead always does the full lookup.

## Change a cap

Set a variable named after the service, for example after moving to a paid plan:

| Variable | Effect |
|---|---|
| `HUNTER_CAP=500` | Allow 500 Hunter credits a month |
| `TREG_CAP=11` | Allow $11 in total, after adding $10 to the $1 credit |
| `FOURSQUARE_CAP=0` | Switch Foursquare off |

`APIFY_CAP`, `EXA_CAP` and `TREG_CAP` are in US dollars. The other names are `GOOGLE_PLACES_CAP`, `GEOAPIFY_CAP`, `TAVILY_CAP`, `BRAVE_CAP`, `SERPAPI_CAP`, `SERPER_CAP`, `FIRECRAWL_CAP`, `TOMBA_CAP`, `VERIFALIA_CAP` and `ZEROBOUNCE_CAP`. Set them like a key, with `npx wrangler secret put`.

Caps count only what this app uses, by calendar day or month in UTC. Use outside the app, or a billing month that starts on another day, is not seen. On services with a card on file (Google, Brave, Foursquare), set a spending limit in their dashboard too.

To see what has been used this month:

```sh
npx wrangler d1 execute neocortex-db --remote --command "SELECT provider, SUM(credits_used) AS used FROM provider_usage WHERE operation = 'free_tier' AND created_at >= strftime('%Y-%m', 'now') GROUP BY provider"
```

## Before you sign up

- **Foursquare:** its [usage guidelines](https://docs.foursquare.com/fsq-developers-places/reference/usage-guidelines) say "no caching permitted" for pay-as-you-go and sandbox customers, except place and photo IDs. This app saves the leads it finds, which breaks that rule, so leave the key unset unless Foursquare agrees in writing. Its pricing page also says both "500" and "up to 10,000" free calls; the cap uses the lower number.
- **Apify:** it scrapes Google Maps, which Google's terms don't allow.
- **Geoapify:** free use requires a visible credit, which the lead page shows. It has no category for some trades, such as HVAC and roofing, and finds those by business name only.
- **ZeroBounce:** the free checks need a signup with a business-domain email. A new account may start with fewer than 100.
- **Verifalia:** one free account per organisation.
- **Brave:** a card is required, even for free use.
- **Firecrawl, Exa, Tavily, Apify:** no card needed.
- **Jina Reader** was left out, because its free tokens are for non-commercial use only.

## For developers

- Caps and secret names: `src/neocortex/scout/free_tier.py`
- Business sources: `src/neocortex/scout/providers/`
- Web search: `src/neocortex/scout/web_search.py`
- Email finders and checkers: `src/neocortex/scout/enrichment/`
