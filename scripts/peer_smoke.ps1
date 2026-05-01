$ErrorActionPreference = 'Stop'
$base = 'http://127.0.0.1:8000'

$self = Invoke-RestMethod "$base/api/peers/self"
Write-Host "self_id = $($self.id)"

$offer = Invoke-RestMethod -Method POST "$base/api/peers/pair/initiate" -ContentType 'application/json' -Body (@{host='127.0.0.1';port=8000}|ConvertTo-Json)
Write-Host "offer: code=$($offer.code) pending_out_peer_id=$($offer.peer_id) remote_status=$($offer.remote_status)"

# The receiving side stored pending_in keyed by our self_id. Accept with role=in.
$accept = Invoke-RestMethod -Method POST "$base/api/peers/pair/accept" -ContentType 'application/json' -Body (@{peer_id=$self.id; code=$offer.code; role='in'}|ConvertTo-Json)
Write-Host "accept ok=$($accept.ok) paired_id=$($accept.peer.peer_id) at $($accept.peer.host):$($accept.peer.port)"

$peers = Invoke-RestMethod "$base/api/peers"
Write-Host "peers count = $(($peers|Measure-Object).Count)"
$peers | ConvertTo-Json -Compress

# Try an authenticated remote chat using the just-paired record.
$rc = Invoke-RestMethod -Method POST "$base/api/peers/$($self.id)/chat" -ContentType 'application/json' -Body (@{text='ping from smoke test'}|ConvertTo-Json)
Write-Host "remote_chat ok=$($rc.ok) status=$($rc.status)"
$rc.data | ConvertTo-Json -Compress -Depth 5

# Remote terminal echo
$rt = Invoke-RestMethod -Method POST "$base/api/peers/$($self.id)/terminal" -ContentType 'application/json' -Body (@{command='echo peer-test-ok'}|ConvertTo-Json)
Write-Host "remote_terminal ok=$($rt.ok) status=$($rt.status)"
$rt.data | ConvertTo-Json -Compress -Depth 5

# Cleanup so subsequent runs start fresh.
$del = Invoke-RestMethod -Method DELETE "$base/api/peers/$($self.id)"
Write-Host "revoked: $($del.ok)"
