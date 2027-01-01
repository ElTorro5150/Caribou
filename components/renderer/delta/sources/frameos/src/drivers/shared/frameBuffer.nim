
import std/json
import std/options
import pixie
import frameos/channels
import frameos/driver_context
import frameos/driver_abi
import frameos/driver_render_hint
import drivers/frameBuffer/frameBuffer as frameBufferDriver


var
  driverContextInstance: DriverContext
  driverInstance: frameBufferDriver.Driver

proc driverLog(payload: JsonNode) =
  log(payload)

proc cloneDriverContext(source: DriverContext): DriverContext =
  var deviceConfig = DeviceConfig(
    vcom: 0.0,
    partial: false,
    partialMaxAreaPercent: 0.0,
    partialMaxRefreshesBeforeFull: 0,
    httpUploadUrl: "",
    httpUploadHeaders: @[],
    pins: PinOverrides(rst: -1, dc: -1, cs: -1, busy: -1, sclk: -1, mosi: -1, pwr: -1),
  )
  var palette = PaletteConfig(colors: @[])
  var config = DriverFrameConfig(
    mode: "",
    device: "",
    debug: false,
    width: 0,
    height: 0,
    deviceConfig: deviceConfig,
    gpioButtons: @[],
    grabKeyboard: false,
    palette: palette,
  )
  var logger = DriverLogger(log: driverLog, enabled: true, debug: false)

  if not source.isNil:
    if not source.logger.isNil:
      logger.enabled = source.logger.enabled
      logger.debug = source.logger.debug
    if not source.frameConfig.isNil:
      # {.cursor.}: a non-owning view of a ref THIS runtime did not allocate.
      # A plain `let` would incref and then decref it inside the library's own
      # ORC runtime, which is the whole hazard (frameos/driver_abi).
      let sourceConfig {.cursor.} = source.frameConfig
      config.mode = sourceConfig.mode
      config.device = sourceConfig.device
      config.debug = sourceConfig.debug
      config.width = sourceConfig.width
      config.height = sourceConfig.height
      config.grabKeyboard = sourceConfig.grabKeyboard
      if not sourceConfig.deviceConfig.isNil:
        deviceConfig.vcom = sourceConfig.deviceConfig.vcom
        deviceConfig.partial = sourceConfig.deviceConfig.partial
        deviceConfig.partialMaxAreaPercent = sourceConfig.deviceConfig.partialMaxAreaPercent
        deviceConfig.partialMaxRefreshesBeforeFull = sourceConfig.deviceConfig.partialMaxRefreshesBeforeFull
        deviceConfig.httpUploadUrl = sourceConfig.deviceConfig.httpUploadUrl
        if not sourceConfig.deviceConfig.pins.isNil:
          deviceConfig.pins = PinOverrides(
            rst: sourceConfig.deviceConfig.pins.rst,
            dc: sourceConfig.deviceConfig.pins.dc,
            cs: sourceConfig.deviceConfig.pins.cs,
            busy: sourceConfig.deviceConfig.pins.busy,
            sclk: sourceConfig.deviceConfig.pins.sclk,
            mosi: sourceConfig.deviceConfig.pins.mosi,
            pwr: sourceConfig.deviceConfig.pins.pwr,
          )
        for header in sourceConfig.deviceConfig.httpUploadHeaders:
          deviceConfig.httpUploadHeaders.add(HttpHeaderPair(name: header.name, value: header.value))
      if not sourceConfig.palette.isNil:
        palette.colors = sourceConfig.palette.colors
      for button in sourceConfig.gpioButtons:
        config.gpioButtons.add(GPIOButton(pin: button.pin, label: button.label, role: button.role))

  result = DriverContext(frameConfig: config, logger: logger)

proc syncHostDriverContext(host: DriverContext, local: DriverContext) =
  if host.isNil or host.frameConfig.isNil or local.isNil or local.frameConfig.isNil:
    return
  host.frameConfig.width = local.frameConfig.width
  host.frameConfig.height = local.frameConfig.height



proc frameos_driver_setup*(driverContextPtr: pointer): bool {.cdecl, exportc, dynlib.} =
  ## The host owns `driverContextPtr`. Borrowed, never owned: a plain `let`
  ## binding would give this library's ORC runtime a destructor for a ref the
  ## host allocated (frameos/driver_abi).
  let hostContext {.cursor.} = cast[DriverContext](driverContextPtr)
  driverContextInstance = cloneDriverContext(hostContext)
  result = frameBufferDriver.setup(driverContextInstance).rebootRequired
  syncHostDriverContext(hostContext, driverContextInstance)


proc frameos_driver_init*(driverContextPtr: pointer, logHook: HostLogProc, sendEventHook: HostSendEventProc): pointer {.cdecl, exportc, dynlib.} =
  setSharedHostCallbacks(logHook, sendEventHook)
  let hostContext {.cursor.} = cast[DriverContext](driverContextPtr)
  driverContextInstance = cloneDriverContext(hostContext)
  driverInstance = frameBufferDriver.init(driverContextInstance)
  syncHostDriverContext(hostContext, driverContextInstance)
  result = cast[pointer](driverInstance)

proc frameos_driver_set_input_hook*(hook: HostInputEventProc) {.cdecl, exportc, dynlib.} =
  ## OPTIONAL symbol (frameos/driver_abi): the host's way to take input as a
  ## struct instead of JSON. A host from before it never calls this, and the
  ## driver's sendInputEvent falls back to the old JSON events.
  setSharedHostInputHook(hook)

proc frameos_driver_render*(driver: pointer, image: pointer) {.cdecl, exportc, dynlib.} =
  if driver.isNil:
    return
  frameBufferDriver.render(cast[frameBufferDriver.Driver](driver), cast[Image](image))

proc frameos_driver_earlier_render_seconds*(driver: pointer): cdouble {.cdecl, exportc, dynlib.} =
  ## Driver -> host: seconds until this driver would like another pass, or a
  ## negative number for "nothing to ask for". The request lives in THIS
  ## library's copy of frameos/driver_render_hint (its own ORC runtime, see
  ## frameos/driver_abi); reading it here is how it reaches the host, and
  ## reading it clears it, so one request is answered once.
  let request = takeEarlierRenderRequest()
  result = if request.isSome: request.get().cdouble else: -1.0

proc frameos_driver_detected_display_size*(driver: pointer): uint64 {.cdecl, exportc, dynlib.} =
  ## Driver -> host: the panel geometry this driver probed after init
  ## (width << 32 | height, 0 for nothing new), from THIS library's copy of
  ## frameos/driver_render_hint. Read once, cleared on read, like the
  ## earlier-render request above.
  packDetectedDisplaySize()



proc frameos_driver_turn_on*(driver: pointer) {.cdecl, exportc, dynlib.} =
  if driver.isNil:
    return
  frameBufferDriver.turnOn(cast[frameBufferDriver.Driver](driver))

proc frameos_driver_turn_off*(driver: pointer) {.cdecl, exportc, dynlib.} =
  if driver.isNil:
    return
  frameBufferDriver.turnOff(cast[frameBufferDriver.Driver](driver))

