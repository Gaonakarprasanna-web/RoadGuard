import React, { useEffect, useMemo, useRef, useState } from "react";
import { Alert, SafeAreaView, ScrollView, StatusBar, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import * as Location from "expo-location";
import * as Speech from "expo-speech";

import { fetchAnomalies } from "./src/api/roadguardApi";
import AnomalyFeedScreen from "./src/screens/AnomalyFeedScreen";
import DetectionScreen from "./src/screens/DetectionScreen";
import MapScreen from "./src/screens/MapScreen";
import { distanceInMeters } from "./src/utils/location";

const ALERT_DISTANCE_METERS = 2000;

export default function App() {
  const [screen, setScreen] = useState("map");
  const [anomalies, setAnomalies] = useState([]);
  const [userLocation, setUserLocation] = useState(null);
  const lastAlertKeyRef = useRef("");

  async function refreshAnomalies() {
    try {
      const data = await fetchAnomalies();
      setAnomalies(data.anomalies || []);
    } catch (error) {
      console.log("RoadGuard mobile refresh failed", error);
    }
  }

  useEffect(() => {
    refreshAnomalies();
    const handle = setInterval(refreshAnomalies, 10000);
    return () => clearInterval(handle);
  }, []);

  useEffect(() => {
    let subscription;

    async function startTracking() {
      const { status } = await Location.requestForegroundPermissionsAsync();
      if (status !== "granted") {
        return;
      }

      const current = await Location.getCurrentPositionAsync({});
      setUserLocation(current.coords);

      subscription = await Location.watchPositionAsync(
        {
          accuracy: Location.Accuracy.Balanced,
          distanceInterval: 50,
          timeInterval: 10000
        },
        (position) => setUserLocation(position.coords)
      );
    }

    startTracking();
    return () => subscription?.remove?.();
  }, []);

  const nearbyHazards = useMemo(() => {
    if (!userLocation) {
      return [];
    }

    return anomalies
      .map((anomaly) => ({
        ...anomaly,
        distance_meters: distanceInMeters(
          userLocation.latitude,
          userLocation.longitude,
          anomaly.latitude,
          anomaly.longitude
        )
      }))
      .filter((anomaly) => anomaly.distance_meters <= ALERT_DISTANCE_METERS)
      .sort((a, b) => a.distance_meters - b.distance_meters);
  }, [anomalies, userLocation]);

  useEffect(() => {
    if (!nearbyHazards.length) {
      lastAlertKeyRef.current = "";
      return;
    }

    const potholes = nearbyHazards.filter((item) => item.type === "pothole");
    if (!potholes.length) {
      return;
    }

    const alertKey = potholes.map((item) => item.id).join(",");
    if (alertKey === lastAlertKeyRef.current) {
      return;
    }
    lastAlertKeyRef.current = alertKey;

    const nearestKm = (potholes[0].distance_meters / 1000).toFixed(1);
    const message = potholes.length === 1
      ? `Pothole detected ${nearestKm} kilometers from your current position.`
      : `${potholes.length} potholes detected nearby. Nearest is ${nearestKm} kilometers away.`;

    Alert.alert("RoadGuard Alert", message);
    Speech.stop();
    Speech.speak(message, { rate: 0.95, pitch: 1.0 });
  }, [nearbyHazards]);

  return (
    <SafeAreaView style={styles.root}>
      <StatusBar barStyle="light-content" />
      <View style={styles.header}>
        <Text style={styles.brand}>RoadGuard</Text>
        <Text style={styles.subtitle}>AI road safety network</Text>
      </View>

      <View style={styles.locationBar}>
        <Text style={styles.locationTitle}>Live GPS</Text>
        <Text style={styles.locationCopy}>
          {userLocation
            ? `${userLocation.latitude.toFixed(4)}, ${userLocation.longitude.toFixed(4)}`
            : "Waiting for location permission"}
        </Text>
      </View>

      <View style={styles.tabs}>
        <TouchableOpacity style={[styles.tab, screen === "map" && styles.tabActive]} onPress={() => setScreen("map")}>
          <Text style={styles.tabText}>Map</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[styles.tab, screen === "detect" && styles.tabActive]} onPress={() => setScreen("detect")}>
          <Text style={styles.tabText}>Detect</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[styles.tab, screen === "feed" && styles.tabActive]} onPress={() => setScreen("feed")}>
          <Text style={styles.tabText}>Feed</Text>
        </TouchableOpacity>
      </View>

      <ScrollView contentContainerStyle={styles.content}>
        {screen === "map" ? (
          <MapScreen
            anomalies={anomalies}
            userLocation={userLocation}
            nearbyHazards={nearbyHazards}
            onRefresh={refreshAnomalies}
          />
        ) : null}
        {screen === "detect" ? (
          <DetectionScreen userLocation={userLocation} onSaved={refreshAnomalies} />
        ) : null}
        {screen === "feed" ? (
          <AnomalyFeedScreen anomalies={anomalies} nearbyHazards={nearbyHazards} onRefresh={refreshAnomalies} />
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: "#08101e"
  },
  header: {
    paddingHorizontal: 20,
    paddingTop: 16,
    paddingBottom: 8
  },
  brand: {
    color: "#f7faff",
    fontSize: 28,
    fontWeight: "700"
  },
  subtitle: {
    color: "#9ab1d8",
    marginTop: 4
  },
  locationBar: {
    marginHorizontal: 20,
    marginBottom: 12,
    padding: 14,
    borderRadius: 18,
    backgroundColor: "#101c33",
    borderWidth: 1,
    borderColor: "#1f335d"
  },
  locationTitle: {
    color: "#7dd3fc",
    fontWeight: "700"
  },
  locationCopy: {
    color: "#d9e8ff",
    marginTop: 4
  },
  tabs: {
    flexDirection: "row",
    gap: 12,
    paddingHorizontal: 20,
    paddingBottom: 8
  },
  tab: {
    flex: 1,
    paddingVertical: 12,
    borderRadius: 999,
    backgroundColor: "#14213d",
    alignItems: "center"
  },
  tabActive: {
    backgroundColor: "#2c7fff"
  },
  tabText: {
    color: "#ffffff",
    fontWeight: "600"
  },
  content: {
    padding: 20,
    gap: 16
  }
});
