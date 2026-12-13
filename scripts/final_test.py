import requests
import json

# Test 1: Crawl run
print("=== TEST 1: Crawl run (3 articles) ===")
payload = {
    'sitemap_url': 'https://support.brilliantdirectories.com/support/sitemap.xml',
    'max_articles': 3,
    'max_concurrent': 2,
    'crawl_delay': 0.5
}
r = requests.post('http://localhost:8001/api/v1/crawl/run', json=payload, timeout=120)
print('Status:', r.status_code)
result = r.json()
print(f"Discovered: {result['total_discovered']}")
print(f"Processed: {result['total_processed']}")
print(f"New: {result['total_new']}")
print(f"Failed: {result['total_failed']}")
if result['errors']:
    print('Errors:', result['errors'][:2])

# Test 2: Incremental sync
print("\n=== TEST 2: Incremental Sync ===")
payload = {
    'sitemap_url': 'https://support.brilliantdirectories.com/support/sitemap.xml',
    'max_articles': 2,
    'max_concurrent': 1,
    'crawl_delay': 0.5
}
r = requests.post('http://localhost:8001/api/v1/sync/incremental', json=payload, timeout=60)
print('Status:', r.status_code)
result = r.json()
print(f"Discovered: {result['total_discovered']}")
print(f"Processed: {result['total_processed']}")
print(f"New: {result['total_new']}")
print(f"Updated: {result['total_updated']}")
print(f"Failed: {result['total_failed']}")
if result['errors']:
    print('Errors:', result['errors'][:2])

# Test 3: Health check
print("\n=== TEST 3: Health check ===")
r = requests.get('http://localhost:8001/health')
print('Status:', r.status_code)
print('Response:', r.json())

print("\n=== ALL TESTS COMPLETED ===")