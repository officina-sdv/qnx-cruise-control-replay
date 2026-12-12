#ifndef CAR_SIMULATION_H
#define CAR_SIMULATION_H

#include <memory>
#include <cstdint>
#include <atomic>
#include <vsomeip/vsomeip.hpp>

// ==================== CC INPUT (provider) ====================
// Service/instance that THIS app offers.
#define CAR_SIM_SERVICE_ID  0x1234
#define CAR_SIM_INSTANCE_ID 0x0001
#define SOMEIP_INTERFACE_VERSION_MAJOR 1
#define SOMEIP_INTERFACE_VERSION_MINOR 0

#define CAR_SIM_SIM_CLOCK_STS_EVENT_ID           0x7724
#define CAR_SIM_EGO_VELOCITY_STS_EVENT_ID        0x7725
#define CAR_SIM_DELTA_SPEED_STS_EVENT_ID         0x7726
#define CAR_SIM_VCU_CC_ENGAGE_STS_EVENT_ID       0x7727

#define CAR_SIM_SIM_CLOCK_STS_EVENTGROUP_ID      CAR_SIM_SIM_CLOCK_STS_EVENT_ID
#define CAR_SIM_EGO_VELOCITY_STS_EVENTGROUP_ID   CAR_SIM_EGO_VELOCITY_STS_EVENT_ID
#define CAR_SIM_DELTA_SPEED_STS_EVENTGROUP_ID    CAR_SIM_DELTA_SPEED_STS_EVENT_ID
#define CAR_SIM_VCU_CC_ENGAGE_STS_EVENTGROUP_ID  CAR_SIM_VCU_CC_ENGAGE_STS_EVENT_ID

// ==================== CC OUTPUT (offer) ====================
// Service/instance that THIS app subscribes to.
#define CC_SERVICE_ID  0x0BB8
#define CC_INSTANCE_ID 0x0001

#define CC_ADAS_CC_TARGET_SPEED_STS_EVENT_ID  0x7788
#define CC_ADAS_THROTTLE_REQ_EVENT_ID         0x7789

#define CC_EVENTGROUP_ID 0x0001

class CarSimulation {
 public:
  CarSimulation();
  ~CarSimulation();

  bool Init();
  void Run();
  void Stop();
  bool IsScenarioComplete() const;
  bool DidScenarioPass() const;

 private:
  // SOME/IP
  std::shared_ptr<vsomeip::application> app_;
  void on_state(vsomeip::state_type_e state);

  // Output (subscription) handlers
  void on_cc_target_speed_sts(const std::shared_ptr<vsomeip::message>& msg);
  void on_cc_throttle_req(const std::shared_ptr<vsomeip::message>& msg);

  // Input (provider) publishers — each event is sent individually
  void publish_car_sim_clock(float timestamp_ms);
  void publish_car_sim_ego_velocity(float speed_kmh);
  void publish_car_sim_delta_speed(float delta_speed_kmh);
  void publish_car_sim_vcu_cc_engage_sts(uint8_t engaged);

  // Simulation state
  std::atomic<bool> stop_requested_{false};
  std::atomic<bool> scenario_complete_{false};
  std::atomic<bool> received_target_speed_{false};
  std::atomic<bool> received_throttle_request_{false};
  std::atomic<unsigned long long> received_target_speed_count_{0};
  std::atomic<unsigned long long> received_throttle_request_count_{0};
  std::atomic<float> current_accel_mps2_{0.0f};     // from ADAS_THROTTLE_REQ
  float current_speed_kmh_{0.0f};
  std::atomic<float> last_target_speed_kmh_{0.0f}; // from ADAS_CC_TARGET_SPEED_STS, if available
};

#endif /* CAR_SIMULATION_H */
