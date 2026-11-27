(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const config = window.SAFESTEP_CONFIG || {apiUrl: ''};
  const userId = localStorage.getItem('safestep-user-id') || crypto.randomUUID();
  localStorage.setItem('safestep-user-id', userId);
  const demoTrips = [];
  let active = null, countdownHandle = null, heartbeatHandle = null, statusPollHandle = null;
  let recorder = null, chunks = [], demoTimer = null;
  let audioContext = null, beepedTripId = null;
  const mode = () => $('mode').value;
  const log = message => {
    const li = document.createElement('li');
    li.textContent = `${new Date().toLocaleTimeString()} · ${mode() === 'demo' ? '[DEMO] ' : '[AWS] '}${message}`;
    $('pipeline').prepend(li);
  };
  const errorText = error => error?.message || String(error);
  const setBusy = busy => ['safe','sos','heartbeat','record'].forEach(id => $(id).disabled = busy);
  const now = () => Math.floor(Date.now() / 1000);
  function prepareAudio() {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return;
    try {
      audioContext ||= new AudioContextClass();
      if (audioContext.state === 'suspended') audioContext.resume().catch(() => {});
    } catch (_) { /* Audio may be unavailable; the on-screen timer still works. */ }
  }
  function playTimerBeep() {
    if (!audioContext || audioContext.state !== 'running') {
      log('Timer ended; this browser did not allow the beep to play.');
      return;
    }
    const start = audioContext.currentTime;
    const oscillator = audioContext.createOscillator();
    const gain = audioContext.createGain();
    oscillator.type = 'square';
    oscillator.frequency.value = 880;
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(0.55, start + 0.04);
    gain.gain.setValueAtTime(0.55, start + 1.25);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 1.4);
    oscillator.connect(gain); gain.connect(audioContext.destination);
    oscillator.start(start); oscillator.stop(start + 1.42);
    log('Timer expired; played one louder sustained alert tone.');
  }
  function demo(method, path, body = {}) {
    if (method === 'GET') return {trips: demoTrips.filter(t => t.userId === userId).slice().reverse(),nextCursor:null,serverTime:now()};
    if (path === '/trips') {
      const trip = {tripId:crypto.randomUUID(),userId,userName:body.userName,note:body.note || '',emergencyContact:body.emergencyContact || '',durationSeconds:body.durationSeconds,status:'ACTIVE',createdAt:now(),expiresAt:now()+body.durationSeconds};
      if (body.lat !== undefined) Object.assign(trip,{lastLat:body.lat,lastLng:body.lng,lastHeartbeatAt:now()});
      if (body.destinationLat !== undefined) Object.assign(trip,{destinationLat:body.destinationLat,destinationLng:body.destinationLng});
      demoTrips.push(trip);
      clearTimeout(demoTimer);
      demoTimer = setTimeout(() => {if (trip.status === 'ACTIVE') {trip.status='SOS_TRIGGERED';trip.triggeredAt=now();log('WaitForCheckIn → EvaluateTripStatus → SOS_TRIGGERED → simulated SNS alert');render();}},body.durationSeconds*1000);
      log('Created ACTIVE trip → started simulated Step Functions timer');
      return {trip:{...trip},serverTime:now()};
    }
    const id = path.split('/')[2], action = path.split('/')[3];
    const trip = demoTrips.find(t => t.tripId === id && t.userId === body.userId);
    if (!trip) throw Error('Trip not found');
    if (trip.status !== 'ACTIVE') throw Error('Trip is no longer active');
    if (action === 'heartbeat') {Object.assign(trip,{lastLat:body.lat,lastLng:body.lng,lastHeartbeatAt:now()});log('Heartbeat saved with last GPS');return {trip:{...trip},serverTime:now()};}
    if (action === 'upload-url') {trip.evidenceKey=`demo/${crypto.randomUUID()}`;log('Evidence attached in simulation');return {uploadUrl:'demo:',method:'PUT',headers:{'Content-Type':body.contentType},evidenceKey:trip.evidenceKey,expiresIn:300};}
    if (action === 'safe') {trip.status='SAFE';trip.completedAt=now();clearTimeout(demoTimer);log('SAFE conditional transition → timer stopped');return {trip:{...trip},serverTime:now(),timerCancellation:'STOPPED'};}
    if (action === 'sos') {trip.status='SOS_TRIGGERED';trip.triggeredAt=now();clearTimeout(demoTimer);log('SOS conditional transition → simulated SNS alert');return {trip:{...trip},serverTime:now(),notificationStatus:'PUBLISHED'};}
    throw Error('Unknown action');
  }
  async function api(method, path, body) {
    if (mode() === 'demo') return demo(method,path,body);
    if (!config.apiUrl) throw Error('Live AWS API URL is not configured');
    const response = await fetch(config.apiUrl.replace(/\/$/,'')+path,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(result.error?.message || `HTTP ${response.status}`);
    return result;
  }
  function location() {
    return new Promise(resolve => {
      if (!navigator.geolocation) {log('Geolocation unavailable');resolve(null);return;}
      navigator.geolocation.getCurrentPosition(p => resolve({lat:p.coords.latitude,lng:p.coords.longitude}),
        e => {log(`Location unavailable: ${e.message}`);resolve(null);},
        {enableHighAccuracy:true,timeout:8000,maximumAge:10000});
    });
  }
  function showTrip(trip) {
    active = trip;
    $('setup').classList.toggle('hidden',!!trip && trip.status === 'ACTIVE');
    $('active').classList.toggle('hidden',!trip || trip.status !== 'ACTIVE');
    if (trip && trip.status === 'ACTIVE') {
      $('active-note').textContent = trip.note || 'No route note';
      $('status-pill').textContent = trip.status;
      if (trip.lastLat === undefined) $('location-status').textContent = 'Location not shared yet.';
      else if (trip.destinationLat !== undefined) {
        const distance = distanceMeters(trip.lastLat, trip.lastLng, trip.destinationLat, trip.destinationLng);
        $('location-status').textContent = `Last location: ${trip.lastLat.toFixed(5)}, ${trip.lastLng.toFixed(5)} · ${distance <= 100 ? 'At destination (within about 100 m)' : `${(distance / 1000).toFixed(2)} km from destination`}`;
      } else $('location-status').textContent = `Last location: ${trip.lastLat}, ${trip.lastLng}. Set a destination to see distance.`;
      updateCountdown();
    }
  }
  function distanceMeters(lat1, lng1, lat2, lng2) {
    const radians = degrees => degrees * Math.PI / 180;
    const dLat = radians(lat2 - lat1), dLng = radians(lng2 - lng1);
    const a = Math.sin(dLat/2)**2 + Math.cos(radians(lat1))*Math.cos(radians(lat2))*Math.sin(dLng/2)**2;
    return 6371000 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
  }
  async function setDestinationFromGps() {
    const button = $('destination-gps'); button.disabled = true;
    try {
      prepareAudio();
      const gps = await location();
      if (!gps) { $('destination-status').textContent = 'Could not read location. Allow location access or enter coordinates.'; return; }
      $('destination-lat').value = gps.lat.toFixed(6);
      $('destination-lng').value = gps.lng.toFixed(6);
      $('destination-status').textContent = 'Destination set to this device’s current location.';
    } finally { button.disabled = false; }
  }
  $('destination-gps').addEventListener('click',setDestinationFromGps);
  function updateCountdown() {
    if (!active || active.status !== 'ACTIVE') return;
    const left = Math.max(0,active.expiresAt-now());
    $('countdown').textContent = `${String(Math.floor(left/60)).padStart(2,'0')}:${String(left%60).padStart(2,'0')}`;
    $('deadline-note').textContent = left ? 'Check in before the timer expires.' : 'Check-in overdue. Alert status is not yet confirmed.';
    if (left === 0 && beepedTripId !== active.tripId) {
      beepedTripId = active.tripId;
      playTimerBeep();
      render();
    }
  }
  async function render() {
    if (active && active.status !== 'ACTIVE') showTrip(null);
    try {
      const data = await api('GET',`/trips?userId=${encodeURIComponent(userId)}`);
      const list = $('recent-list');list.replaceChildren();
      if (!data.trips.length) {const li=document.createElement('li');li.textContent='No trips yet.';list.append(li);}
      for (const trip of data.trips.slice(0,10)) {
        const li=document.createElement('li'), name=document.createElement('span'), status=document.createElement('strong');
        name.textContent=`${trip.userName} · ${new Date(trip.createdAt*1000).toLocaleString()}`;
        status.textContent=trip.status;li.append(name,status);list.append(li);
        if (active?.tripId===trip.tripId && trip.status!=='ACTIVE') {active=trip;showTrip(null);log(`Trip status: ${trip.status}`);}
      }
    } catch (e) {log(`Recent trips unavailable: ${errorText(e)}`);}
  }
  $('trip-form').addEventListener('submit',async e => {
    e.preventDefault();prepareAudio();$('trip-form').querySelector('button').disabled=true;
    try {
      const body={userId,userName:$('name').value.trim(),note:$('note').value,emergencyContact:$('contact').value,durationSeconds:Number($('duration').value)};
      const destinationLat = $('destination-lat').value.trim(), destinationLng = $('destination-lng').value.trim();
      if (destinationLat !== '' || destinationLng !== '') {
        if (destinationLat === '' || destinationLng === '') throw Error('Enter both destination latitude and longitude.');
        body.destinationLat = Number(destinationLat); body.destinationLng = Number(destinationLng);
        if (!Number.isFinite(body.destinationLat) || Math.abs(body.destinationLat)>90 || !Number.isFinite(body.destinationLng) || Math.abs(body.destinationLng)>180) throw Error('Destination coordinates are outside valid GPS ranges.');
      }
      const gps=await location();if(gps) Object.assign(body,gps);
      const data=await api('POST','/trips',body);showTrip(data.trip);log('Trip started; check-in timer running');await render();
    } catch (err) {log(`Could not start trip: ${errorText(err)}`);alert(errorText(err));}
    finally {$('trip-form').querySelector('button').disabled=false;}
  });
  async function heartbeat() {
    if (!active || active.status!=='ACTIVE') return;
    const gps=await location();if(!gps) return;
    try {const data=await api('POST',`/trips/${active.tripId}/heartbeat`,{userId,...gps});showTrip(data.trip);log('GPS heartbeat accepted');}
    catch(e){log(`Heartbeat failed: ${errorText(e)}`);}
  }
  $('heartbeat').onclick=heartbeat;
  async function finish(action) {
    if (!active) return;
    const id=active.tripId;setBusy(true);
    try {const data=await api('POST',`/trips/${id}/${action}`,{userId});active=data.trip;showTrip(null);log(action==='safe'?`Marked SAFE; timer ${data.timerCancellation}`:`SOS_TRIGGERED; SNS publish ${data.notificationStatus}`);await render();}
    catch(e){log(`${action.toUpperCase()} failed: ${errorText(e)}`);alert(`${action.toUpperCase()} failed: ${errorText(e)}`);await render();}
    finally{setBusy(false);}
  }
  $('safe').onclick=()=>finish('safe');$('sos').onclick=()=>finish('sos');
  async function attach(file) {
    if (!active || !file) return;
    if (file.size > 10*1024*1024) {log('Evidence must be 10 MiB or smaller');return;}
    if (!['audio/webm','audio/mp4','image/jpeg','image/png'].includes(file.type)) {log('Unsupported evidence format');return;}
    try {
      $('evidence-status').textContent='Uploading…';
      const data=await api('POST',`/trips/${active.tripId}/upload-url`,{userId,contentType:file.type});
      if (mode()==='live') {
        const response=await fetch(data.uploadUrl,{method:'PUT',headers:data.headers,body:file});
        if(!response.ok)throw Error(`S3 upload failed: HTTP ${response.status}`);
      }
      $('evidence-status').textContent=`Attached: ${file.name || file.type}`;log('Evidence PUT completed');
    }catch(e){$('evidence-status').textContent='Evidence upload failed.';log(errorText(e));}
  }
  $('photo').onchange=e=>attach(e.target.files?.[0]);
  $('record').onclick=async()=>{
    if(recorder?.state==='recording'){recorder.stop();return;}
    if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder){log('Voice recording is unavailable in this browser');return;}
    let stream;
    try{
      const type=['audio/webm','audio/mp4'].find(t=>MediaRecorder.isTypeSupported(t));
      if(!type)throw Error('No supported audio format');
      stream=await navigator.mediaDevices.getUserMedia({audio:true});
      chunks=[];recorder=new MediaRecorder(stream,{mimeType:type});
      recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};
      recorder.onstop=()=>{const blob=new Blob(chunks,{type});stream.getTracks().forEach(t=>t.stop());$('record').textContent='Record voice note';attach(new File([blob],`voice.${type==='audio/mp4'?'mp4':'webm'}`,{type}));};
      recorder.start();$('record').textContent='Stop recording';log('Voice recording started');
    }catch(e){stream?.getTracks().forEach(t=>t.stop());log(`Microphone unavailable: ${errorText(e)}`);}
  };
  $('mode').onchange=()=>{if(active?.status==='ACTIVE'){log('Finish the active trip before switching modes');$('mode').value=mode()==='demo'?'live':'demo';return;}
    $('mode-note').textContent=mode()==='demo'?'Simulated alerts. No AWS requests.':'Real AWS calls. Requires deployed API.';
    log(`Switched to ${mode()}`);render();};
  $('refresh').onclick=render;$('clear-log').onclick=()=> $('pipeline').replaceChildren();
  countdownHandle=setInterval(updateCountdown,1000);
  heartbeatHandle=setInterval(()=>{if(active?.status==='ACTIVE')heartbeat();},10000);
  statusPollHandle=setInterval(()=>{if(active?.status==='ACTIVE' && active.expiresAt<=now())render();},5000);
  log('Ready');render();
})();
