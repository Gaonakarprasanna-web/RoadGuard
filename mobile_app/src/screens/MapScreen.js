import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import MapView, { Circle, Marker } from "react-native-maps";

function severityColor(severity) {
  const palette = {
    low: "#45f0b1",
    medium: "#ffcc4d",
    high: "#ff8a3d",
    critical: "#ff5d73"
  };
  return palette[severity] || "#57b9ff";
}

export default function MapScreen({ anomalies, userLocation, nearbyHazards, onRefresh }) {
  const initialRegion = userLocation
    ? {
        latitude: userLocation.latitude,
        longitude: userLocation.longitude,
        latitudeDelta: 0.08,
        longitudeDelta: 0.08
      }
    : {
        latitude: 12.9716,
        longitude: 77.5946,
        latitudeDelta: 0.8,
        longitudeDelta: 0.8
      };

  return (
    <View style={styles.panel}>
      <View style={styles.header}>
        <View>
          <Text style={styles.title}>Live Safety Map</Text>
          <Text style={styles.copy}>Shared anomalies update in real time across RoadGuard users.</Text>
        </View>
        <TouchableOpacity onPress={onRefresh}>
          <Text style={styles.refresh}>Refresh</Text>
        </TouchableOpacity>
      </View>

      <MapView style={styles.map} initialRegion={initialRegion} showsUserLocation={Boolean(userLocation)}>
        {userLocation ? (
          <Circle
            center={{ latitude: userLocation.latitude, longitude: userLocation.longitude }}
            radius={2000}
            strokeColor="rgba(125, 249, 255, 0.85)"
            fillColor="rgba(125, 249, 255, 0.12)"
          />
        ) : null}

        {anomalies.map((anomaly) => (
          <Marker
            key={anomaly.id}
            coordinate={{ latitude: anomaly.latitude, longitude: anomaly.longitude }}
            title={anomaly.type.replace("_", " ")}
            description={`${anomaly.road_name || "Unknown road"} - ${anomaly.severity}`}
            pinColor={severityColor(anomaly.severity)}
          />
        ))}
      </MapView>

      <View style={styles.alertPanel}>
        <Text style={styles.alertTitle}>Nearby Hazard Alerts</Text>
        {nearbyHazards.length ? (
          nearbyHazards.slice(0, 3).map((hazard) => (
            <Text key={hazard.id} style={styles.alertCopy}>
              {hazard.type.replace("_", " ")} - {(hazard.distance_meters / 1000).toFixed(1)} km - {hazard.severity}
            </Text>
          ))
        ) : (
          <Text style={styles.alertCopy}>No hazards within 2 km of your current location.</Text>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  panel: {
    backgroundColor: "#101c33",
    borderRadius: 24,
    padding: 18,
    borderWidth: 1,
    borderColor: "#1f335d"
  },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: 12,
    marginBottom: 14
  },
  title: {
    color: "#ffffff",
    fontSize: 20,
    fontWeight: "700"
  },
  copy: {
    color: "#9ab1d8",
    marginTop: 4
  },
  refresh: {
    color: "#7dd3fc",
    fontWeight: "700"
  },
  map: {
    width: "100%",
    height: 420,
    borderRadius: 18
  },
  alertPanel: {
    marginTop: 14,
    padding: 14,
    borderRadius: 18,
    backgroundColor: "#0d1628"
  },
  alertTitle: {
    color: "#ffffff",
    fontWeight: "700",
    marginBottom: 8
  },
  alertCopy: {
    color: "#dceaff",
    marginTop: 6
  }
});
