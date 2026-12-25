# Mistah Neymar Billing - Universal MikroTik Onboarding Script
# Works on RB960, RB951, hAP lite (RouterOS v6 and v7)

# 1. Enable RouterOS API
/ip service enable api

# 2. Create dedicated billing API user (change password before running!)
/user add name=mikrobill group=full password="ChangeMeStrongApiPass123!"

# 3. Allow unauthenticated Hotspot clients to reach Mistah Neymar Billing (M-Pesa STK Push)
/ip hotspot walled-garden add dst-host=mistah-neymar-billing.onrender.com action=allow comment="Mistah Neymar Billing"

# 4. Optional: Set a clear router identity
/system identity set name="Mistah-Neymar-Router-01"
