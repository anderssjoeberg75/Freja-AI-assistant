/**
 * F.R.E.J.A. Optics & Camera Module
 */
window.FrejaCamera = {
    cameraStream: null,
    savedCameraId: null,
    isScreenShare: false,
    _lastDeviceSignature: null,
    _switchingPromise: null,

    init() {
        this.savedCameraId = localStorage.getItem("freja_camera_device_id") || null;
        if (navigator.mediaDevices && typeof navigator.mediaDevices.addEventListener === 'function') {
            navigator.mediaDevices.addEventListener('devicechange', () => {
                this.loadCameraDevices(true);
            });
        }
    },

    async loadCameraDevices(forceRebuild = false) {
        const selectCam = document.getElementById('select-camera');
        if (!selectCam) return;
        
        try {
            if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) {
                console.warn("[CAMERA] MediaDevices API not supported in this browser environment.");
                selectCam.innerHTML = '<option value="off">Camera not supported</option>';
                return;
            }

            let devices = await navigator.mediaDevices.enumerateDevices();
            let videoDevices = devices.filter(d => d.kind === 'videoinput');
            
            // If any camera device lacks a label or deviceId, request media permission to unlock all device IDs/labels
            if (videoDevices.length > 0 && videoDevices.some(d => !d.label || !d.deviceId)) {
                try {
                    const tempStream = await navigator.mediaDevices.getUserMedia({ video: true });
                    tempStream.getTracks().forEach(t => t.stop());
                    devices = await navigator.mediaDevices.enumerateDevices();
                    videoDevices = devices.filter(d => d.kind === 'videoinput');
                } catch (permErr) {
                    console.warn("[CAMERA] User denied camera permission or camera busy:", permErr);
                }
            }

            const activeValue = (selectCam.value && selectCam.value !== 'off')
                ? selectCam.value
                : (this.savedCameraId || 'off');

            // Avoid rebuilding <select> DOM options if the camera list hasn't changed,
            // so opening the dropdown never destroys options mid-selection.
            const signature = videoDevices.map(d => `${d.deviceId}:${d.label}`).join('|');
            if (!forceRebuild && this._lastDeviceSignature === signature && selectCam.options.length > 1) {
                if (activeValue && Array.from(selectCam.options).some(o => o.value === activeValue)) {
                    selectCam.value = activeValue;
                }
                return;
            }
            this._lastDeviceSignature = signature;
            
            selectCam.innerHTML = '<option value="off">Scanner off</option>';

            // Add A.D.A. V2 style Live Screen / Window Share option
            const screenOpt = document.createElement('option');
            screenOpt.value = "screen:display";
            screenOpt.textContent = "🖥️ Share Screen / Window (Live)";
            if (activeValue === "screen:display") {
                screenOpt.selected = true;
            }
            selectCam.appendChild(screenOpt);
            
            if (videoDevices.length === 0) {
                console.warn("[CAMERA] No camera devices found.");
                return;
            }
            
            videoDevices.forEach((device, index) => {
                const option = document.createElement('option');
                option.value = device.deviceId;
                option.textContent = device.label || `Kamera ${index + 1}`;
                
                if (activeValue && device.deviceId === activeValue) {
                    option.selected = true;
                }
                
                selectCam.appendChild(option);
            });
            
            // Auto start camera on initial boot if we have a saved, active camera stream
            if (this.savedCameraId && this.savedCameraId !== 'off' && !this.cameraStream && !this._switchingPromise) {
                if (videoDevices.some(d => d.deviceId === this.savedCameraId)) {
                    selectCam.value = this.savedCameraId;
                    this.startCameraStream(this.savedCameraId);
                }
            }
            
            console.log("[CAMERA] Enumerated video input devices:", videoDevices);
        } catch (e) {
            console.error("[CAMERA] Failed to enumerate devices:", e);
        }
    },

    async startCameraStream(deviceId) {
        const video = document.getElementById('webcam-video');
        const status = document.getElementById('scanner-status');
        const capCamera = document.getElementById('cap-camera');
        const selectCam = document.getElementById('select-camera');
        
        this.stopCameraStream();
        
        if (!deviceId || deviceId === 'off') {
            localStorage.setItem("freja_camera_device_id", "off");
            this.savedCameraId = 'off';
            this.isScreenShare = false;
            if (selectCam) selectCam.value = 'off';
            return;
        }

        // Screen / Window Share mode (A.D.A. V2 style screen vision)
        if (deviceId === 'screen:display') {
            if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
                if (window.uiController) {
                    window.uiController.writeLog("SCREEN SHARE NOT SUPPORTED IN THIS BROWSER", "err");
                }
                if (selectCam) selectCam.value = 'off';
                return;
            }
            try {
                const stream = await navigator.mediaDevices.getDisplayMedia({
                    video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 10 } },
                    audio: false
                });
                this.cameraStream = stream;
                this.isScreenShare = true;
                this.savedCameraId = 'off'; // Don't auto-prompt getDisplayMedia on page reload
                if (selectCam) selectCam.value = 'screen:display';

                const track = stream.getVideoTracks()[0];
                if (track) {
                    track.addEventListener('ended', () => {
                        this.stopCameraStream();
                        if (selectCam) selectCam.value = 'off';
                    });
                }

                if (video) {
                    video.srcObject = stream;
                    video.classList.add('active');
                    try { await video.play(); } catch (e) {}
                }
                if (status) status.textContent = "SCANNING: LIVE SCREEN SHARE";
                if (capCamera) capCamera.classList.add('active');
                if (window.uiController) {
                    window.uiController.writeLog(`SCREEN SHARE LINK ACTIVE (${track?.label || 'Display'})`, "sys");
                }
                if (window.soundSynth) window.soundSynth.playNotify();
            } catch (err) {
                console.warn("[CAMERA] Screen share cancelled or failed:", err);
                if (selectCam) selectCam.value = 'off';
                this.stopCameraStream();
            }
            return;
        }

        this.isScreenShare = false;
        localStorage.setItem("freja_camera_device_id", deviceId);
        this.savedCameraId = deviceId;
        if (selectCam && selectCam.value !== deviceId) {
            selectCam.value = deviceId;
        }

        if (window.uiController) {
            window.uiController.writeLog("ESTABLISHING OPTICAL LINK...", "sys");
        }
        if (window.soundSynth) window.soundSynth.playClick();
        
        const switchOp = (async () => {
            try {
                // Brief pause after stopping previous tracks so Windows USB video drivers
                // release the previous camera handle cleanly before opening the next one.
                await new Promise(resolve => setTimeout(resolve, 150));

                let stream;
                try {
                    // Use exact deviceId so the browser never silently substitutes the default webcam
                    stream = await navigator.mediaDevices.getUserMedia({
                        video: {
                            deviceId: { exact: deviceId },
                            width: { ideal: 640 },
                            height: { ideal: 480 }
                        }
                    });
                } catch (innerErr) {
                    console.warn("[CAMERA] Resolution constraints failed for exact deviceId, retrying with exact deviceId only...", innerErr);
                    // Keep { exact: deviceId } on fallback so the selected camera is still enforced
                    stream = await navigator.mediaDevices.getUserMedia({
                        video: {
                            deviceId: { exact: deviceId }
                        }
                    });
                }
                
                this.cameraStream = stream;
                const activeTrack = stream.getVideoTracks()[0];
                const actualDeviceId = activeTrack?.getSettings?.()?.deviceId || deviceId;
                const activeLabel = activeTrack?.label || deviceId;
                this.savedCameraId = actualDeviceId;
                localStorage.setItem("freja_camera_device_id", actualDeviceId);
                if (selectCam && Array.from(selectCam.options).some(o => o.value === actualDeviceId)) {
                    selectCam.value = actualDeviceId;
                }
                
                if (video) {
                    video.srcObject = stream;
                    video.classList.add('active');
                    try {
                        await video.play();
                    } catch (playErr) {
                        console.warn("[CAMERA] video.play() warning:", playErr);
                    }
                }
                
                if (status) {
                    status.textContent = "SCANNING: SUBJECT ACTIVE";
                }
                
                if (capCamera) {
                    capCamera.classList.add('active');
                }
                
                if (window.uiController) {
                    window.uiController.writeLog(`OPTICAL CHANNEL SECURED (${activeLabel})`, "sys");
                }
                if (window.soundSynth) window.soundSynth.playNotify();
                
                // Refresh labels if needed without clobbering the dropdown
                setTimeout(() => this.loadCameraDevices(false), 500);
                
            } catch (e) {
                console.error("[CAMERA] Failed to acquire stream for deviceId:", deviceId, e);
                if (window.uiController) {
                    window.uiController.writeLog(`OPTICAL CAPTURE FAILED (${e.name || 'Error'})`, "err");
                }
                if (window.soundSynth) window.soundSynth.playError();
                
                if (selectCam) selectCam.value = 'off';
                this.stopCameraStream();
            } finally {
                this._switchingPromise = null;
            }
        })();

        this._switchingPromise = switchOp;
        return switchOp;
    },

    stopCameraStream() {
        const video = document.getElementById('webcam-video');
        const status = document.getElementById('scanner-status');
        const capCamera = document.getElementById('cap-camera');
        
        if (this.cameraStream) {
            this.cameraStream.getTracks().forEach(track => track.stop());
            this.cameraStream = null;
        }
        this.isScreenShare = false;
        
        if (video) {
            video.srcObject = null;
            video.classList.remove('active');
        }
        
        if (status) {
            status.textContent = "OPTICS OFFLINE";
        }
        
        if (capCamera) {
            capCamera.classList.remove('active');
        }
    }
};
